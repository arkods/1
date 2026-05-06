from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload

from app.db.models import (
    CompetitionEdition,
    Match,
    ModelVersion,
    Prediction,
    SimulationRun,
    SimulationTeamResult,
    TeamRankingFifa,
    TeamRatingInternal,
)


FIFA_2026_GROUPS = tuple(chr(code) for code in range(ord("A"), ord("L") + 1))
FIFA_2026_THIRD_PLACE_SLOTS: dict[str, tuple[str, ...]] = {
    "m74_away": ("A", "B", "C", "D", "F"),
    "m76_away": ("E", "F", "G", "I", "J"),
    "m77_away": ("C", "D", "F", "G", "H"),
    "m79_away": ("C", "E", "F", "H", "I"),
    "m80_away": ("E", "H", "I", "J", "K"),
    "m81_away": ("B", "E", "F", "I", "J"),
    "m82_away": ("A", "E", "H", "I", "J"),
    "m87_away": ("D", "E", "I", "J", "L"),
}
FIFA_2026_ROUND_OF_32 = (
    ("m73", ("group", "A", 2), ("group", "B", 2)),
    ("m74", ("group", "E", 1), ("third_slot", "m74_away")),
    ("m75", ("group", "H", 1), ("group", "G", 2)),
    ("m76", ("group", "D", 1), ("third_slot", "m76_away")),
    ("m77", ("group", "L", 1), ("third_slot", "m77_away")),
    ("m78", ("group", "F", 1), ("group", "C", 2)),
    ("m79", ("group", "I", 1), ("third_slot", "m79_away")),
    ("m80", ("group", "C", 1), ("third_slot", "m80_away")),
    ("m81", ("group", "K", 1), ("third_slot", "m81_away")),
    ("m82", ("group", "G", 1), ("third_slot", "m82_away")),
    ("m83", ("group", "L", 2), ("group", "F", 2)),
    ("m84", ("group", "D", 2), ("group", "E", 2)),
    ("m85", ("group", "J", 1), ("group", "I", 2)),
    ("m86", ("group", "B", 1), ("group", "H", 2)),
    ("m87", ("group", "K", 2), ("third_slot", "m87_away")),
    ("m88", ("group", "A", 1), ("group", "J", 2)),
)
FIFA_2026_ROUND_OF_16 = (
    ("m89", "m74", "m77"),
    ("m90", "m73", "m75"),
    ("m91", "m76", "m78"),
    ("m92", "m79", "m87"),
    ("m93", "m80", "m83"),
    ("m94", "m85", "m86"),
    ("m95", "m81", "m82"),
    ("m96", "m84", "m88"),
)
FIFA_2026_QUARTERFINALS = (
    ("m97", "m89", "m90"),
    ("m98", "m91", "m92"),
    ("m99", "m93", "m94"),
    ("m100", "m95", "m96"),
)
FIFA_2026_SEMIFINALS = (
    ("m101", "m97", "m98"),
    ("m102", "m99", "m100"),
)
FIFA_2026_FINAL = ("m104", "m101", "m102")


@dataclass
class SimulationSummary:
    simulation_run_id: int
    iterations: int
    teams_written: int


@dataclass
class TeamTableStats:
    points: int = 0
    goals_for: int = 0
    goals_against: int = 0

    @property
    def goal_difference(self) -> int:
        return self.goals_for - self.goals_against


@dataclass
class SampledMatchResult:
    home_team_id: int
    away_team_id: int
    home_goals: int
    away_goals: int


@dataclass
class ThirdPlaceTeam:
    group_name: str
    team_id: int
    points: int
    goal_difference: int
    goals_for: int


class SimulationService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.team_strengths: dict[int, float] = {}
        self.group_size_by_name: dict[str, int] = {}

    def run_for_edition(self, edition_id: int, iterations: int = 1000) -> SimulationSummary:
        edition = self.db.get(CompetitionEdition, edition_id)
        if edition is None:
            raise ValueError("Edition not found")
        predictions = self._load_group_predictions(edition_id)
        if not predictions:
            raise ValueError("No group-stage predictions found for simulation")

        self.group_size_by_name = self._group_sizes(predictions)
        self.team_strengths = self._load_team_strengths(predictions)
        model_version = self._resolve_model_version(predictions)

        run = SimulationRun(
            edition_id=edition_id,
            model_version_id=model_version.id,
            run_at=datetime.now(timezone.utc),
            iterations=iterations,
            config_json={
                "method": "group-monte-carlo",
                "format": "fifa_2026" if self._can_use_fifa_2026_bracket() else "generic_knockout",
            },
            summary_json={},
        )
        self.db.add(run)
        self.db.flush()
        self.db.execute(delete(SimulationTeamResult).where(SimulationTeamResult.simulation_run_id == run.id))

        counters = defaultdict(lambda: defaultdict(float))
        for _ in range(iterations):
            tables, results = self._simulate_groups(predictions)
            ranking = self._rank_groups(tables, results)
            group_stage_summary = self._collect_qualifiers(ranking, tables)
            for stage_name, team_ids in group_stage_summary.items():
                for team_id in team_ids:
                    counters[team_id][stage_name] += 1
            for group_name, standings in ranking.items():
                for position, team_id in enumerate(standings, start=1):
                    counters[team_id][f"group_{position}"] += 1

            if self._can_use_fifa_2026_bracket():
                knockout_summary = self._simulate_fifa_2026_knockout(ranking, tables)
            else:
                knockout_summary = self._simulate_generic_knockout(group_stage_summary["advance_group"])
            for stage_name, team_ids in knockout_summary.items():
                for team_id in team_ids:
                    counters[team_id][stage_name] += 1

        max_group_size = max(self.group_size_by_name.values(), default=4)
        for team_id, team_counter in counters.items():
            result = SimulationTeamResult(
                simulation_run_id=run.id,
                team_id=team_id,
                group_finish_probs_json={
                    str(position): round(team_counter.get(f"group_{position}", 0.0) / iterations, 6)
                    for position in range(1, max_group_size + 1)
                },
                advance_group_prob=round(team_counter.get("advance_group", 0.0) / iterations, 6),
                round_of_32_prob=round(team_counter.get("round_of_32", 0.0) / iterations, 6),
                round_of_16_prob=round(team_counter.get("round_of_16", 0.0) / iterations, 6),
                quarterfinal_prob=round(team_counter.get("quarterfinal", 0.0) / iterations, 6),
                semifinal_prob=round(team_counter.get("semifinal", 0.0) / iterations, 6),
                final_prob=round(team_counter.get("final", 0.0) / iterations, 6),
                champion_prob=round(team_counter.get("champion", 0.0) / iterations, 6),
            )
            self.db.add(result)

        run.summary_json = {
            "teams": len(counters),
            "groups": len(self.group_size_by_name),
            "format": run.config_json["format"],
        }
        self.db.add(run)
        self.db.commit()
        return SimulationSummary(simulation_run_id=run.id, iterations=iterations, teams_written=len(counters))

    def _load_group_predictions(self, edition_id: int) -> list[Prediction]:
        stmt = (
            select(Prediction)
            .options(joinedload(Prediction.match), joinedload(Prediction.model_version))
            .join(Match, Prediction.match_id == Match.id)
            .where(
                Prediction.is_current.is_(True),
                Match.edition_id == edition_id,
                Match.group_name.is_not(None),
            )
            .order_by(Match.kickoff_at.asc(), Prediction.predicted_at.desc())
        )
        rows = self.db.scalars(stmt).all()
        deduped: dict[int, Prediction] = {}
        for prediction in rows:
            if prediction.match_id not in deduped:
                deduped[prediction.match_id] = prediction
        return list(deduped.values())

    def _resolve_model_version(self, predictions: list[Prediction]) -> ModelVersion:
        return predictions[0].model_version

    def _group_sizes(self, predictions: list[Prediction]) -> dict[str, int]:
        groups: dict[str, set[int]] = defaultdict(set)
        for prediction in predictions:
            match = prediction.match
            if match.group_name is None:
                continue
            groups[match.group_name].add(match.home_team_id)
            groups[match.group_name].add(match.away_team_id)
        return {group_name: len(team_ids) for group_name, team_ids in groups.items()}

    def _load_team_strengths(self, predictions: list[Prediction]) -> dict[int, float]:
        team_ids = {
            prediction.match.home_team_id
            for prediction in predictions
        } | {
            prediction.match.away_team_id
            for prediction in predictions
        }
        strengths: dict[int, float] = {}

        rating_rows = self.db.scalars(
            select(TeamRatingInternal)
            .where(TeamRatingInternal.team_id.in_(team_ids))
            .order_by(TeamRatingInternal.team_id.asc(), TeamRatingInternal.rating_date.desc())
        ).all()
        for row in rating_rows:
            strengths.setdefault(row.team_id, float(row.overall_rating))

        fifa_rows = self.db.scalars(
            select(TeamRankingFifa)
            .where(TeamRankingFifa.team_id.in_(team_ids))
            .order_by(TeamRankingFifa.team_id.asc(), TeamRankingFifa.ranking_date.desc())
        ).all()
        for row in fifa_rows:
            strengths.setdefault(row.team_id, float(row.ranking_points))

        for team_id in team_ids:
            strengths.setdefault(team_id, 1500.0)
        return strengths

    def _simulate_groups(
        self,
        predictions: list[Prediction],
    ) -> tuple[dict[str, dict[int, TeamTableStats]], dict[str, list[SampledMatchResult]]]:
        tables: dict[str, dict[int, TeamTableStats]] = defaultdict(dict)
        results: dict[str, list[SampledMatchResult]] = defaultdict(list)

        for prediction in predictions:
            match = prediction.match
            if match.group_name is None:
                continue
            home_goals, away_goals = self._sample_scoreline(prediction)
            group_name = match.group_name
            home_stats = tables[group_name].setdefault(match.home_team_id, TeamTableStats())
            away_stats = tables[group_name].setdefault(match.away_team_id, TeamTableStats())

            home_stats.goals_for += home_goals
            home_stats.goals_against += away_goals
            away_stats.goals_for += away_goals
            away_stats.goals_against += home_goals

            if home_goals > away_goals:
                home_stats.points += 3
            elif away_goals > home_goals:
                away_stats.points += 3
            else:
                home_stats.points += 1
                away_stats.points += 1

            results[group_name].append(
                SampledMatchResult(
                    home_team_id=match.home_team_id,
                    away_team_id=match.away_team_id,
                    home_goals=home_goals,
                    away_goals=away_goals,
                )
            )
        return tables, results

    def _rank_groups(
        self,
        tables: dict[str, dict[int, TeamTableStats]],
        results: dict[str, list[SampledMatchResult]],
    ) -> dict[str, list[int]]:
        ranking: dict[str, list[int]] = {}
        for group_name, team_stats in tables.items():
            ranking[group_name] = self._rank_group(group_name, team_stats, results.get(group_name, []))
        return ranking

    def _rank_group(
        self,
        group_name: str,
        team_stats: dict[int, TeamTableStats],
        results: list[SampledMatchResult],
    ) -> list[int]:
        ordered = sorted(
            team_stats.keys(),
            key=lambda team_id: self._group_sort_key(team_id, team_stats),
            reverse=True,
        )

        final_order: list[int] = []
        index = 0
        while index < len(ordered):
            tied = [ordered[index]]
            index += 1
            while index < len(ordered) and self._is_same_group_record(ordered[index], tied[0], team_stats):
                tied.append(ordered[index])
                index += 1
            if len(tied) == 1:
                final_order.extend(tied)
                continue
            final_order.extend(self._break_group_tie(group_name, tied, team_stats, results))
        return final_order

    def _group_sort_key(self, team_id: int, team_stats: dict[int, TeamTableStats]) -> tuple[int, int, int, float, int]:
        stats = team_stats[team_id]
        return (
            stats.points,
            stats.goal_difference,
            stats.goals_for,
            self.team_strengths.get(team_id, 1500.0),
            -team_id,
        )

    def _is_same_group_record(self, left_team_id: int, right_team_id: int, team_stats: dict[int, TeamTableStats]) -> bool:
        left = team_stats[left_team_id]
        right = team_stats[right_team_id]
        return (
            left.points == right.points
            and left.goal_difference == right.goal_difference
            and left.goals_for == right.goals_for
        )

    def _break_group_tie(
        self,
        group_name: str,
        team_ids: list[int],
        full_stats: dict[int, TeamTableStats],
        results: list[SampledMatchResult],
    ) -> list[int]:
        subset_stats = self._build_head_to_head_stats(set(team_ids), results)
        return sorted(
            team_ids,
            key=lambda team_id: (
                subset_stats[team_id].points,
                subset_stats[team_id].goal_difference,
                subset_stats[team_id].goals_for,
                full_stats[team_id].goal_difference,
                full_stats[team_id].goals_for,
                self.team_strengths.get(team_id, 1500.0),
                -team_id,
            ),
            reverse=True,
        )

    def _build_head_to_head_stats(
        self,
        team_ids: set[int],
        results: list[SampledMatchResult],
    ) -> dict[int, TeamTableStats]:
        subset_stats = {team_id: TeamTableStats() for team_id in team_ids}
        for result in results:
            if result.home_team_id not in team_ids or result.away_team_id not in team_ids:
                continue
            home = subset_stats[result.home_team_id]
            away = subset_stats[result.away_team_id]
            home.goals_for += result.home_goals
            home.goals_against += result.away_goals
            away.goals_for += result.away_goals
            away.goals_against += result.home_goals
            if result.home_goals > result.away_goals:
                home.points += 3
            elif result.away_goals > result.home_goals:
                away.points += 3
            else:
                home.points += 1
                away.points += 1
        return subset_stats

    def _collect_qualifiers(
        self,
        ranking: dict[str, list[int]],
        tables: dict[str, dict[int, TeamTableStats]],
    ) -> dict[str, list[int]]:
        top_two = [team_id for team_ids in ranking.values() for team_id in team_ids[:2]]
        third_place_rankings = self._rank_third_place_teams(ranking, tables)

        if self._can_use_fifa_2026_bracket():
            best_thirds = third_place_rankings[:8]
            return {
                "advance_group": top_two + [entry.team_id for entry in best_thirds],
                "round_of_32": top_two + [entry.team_id for entry in best_thirds],
            }

        all_ranked = [team_id for team_ids in ranking.values() for team_id in team_ids]
        entrants = top_two[:]
        for entry in third_place_rankings:
            if entry.team_id not in entrants:
                entrants.append(entry.team_id)
        for team_id in all_ranked:
            if team_id not in entrants:
                entrants.append(team_id)

        bracket_size = self._target_bracket_size(len(all_ranked))
        entrants = entrants[:bracket_size]
        return {
            "advance_group": entrants[:],
        }

    def _rank_third_place_teams(
        self,
        ranking: dict[str, list[int]],
        tables: dict[str, dict[int, TeamTableStats]],
    ) -> list[ThirdPlaceTeam]:
        rows: list[ThirdPlaceTeam] = []
        for group_name, team_ids in ranking.items():
            if len(team_ids) < 3:
                continue
            team_id = team_ids[2]
            stats = tables[group_name][team_id]
            rows.append(
                ThirdPlaceTeam(
                    group_name=group_name,
                    team_id=team_id,
                    points=stats.points,
                    goal_difference=stats.goal_difference,
                    goals_for=stats.goals_for,
                )
            )
        rows.sort(
            key=lambda item: (
                item.points,
                item.goal_difference,
                item.goals_for,
                self.team_strengths.get(item.team_id, 1500.0),
                -item.team_id,
            ),
            reverse=True,
        )
        return rows

    def _can_use_fifa_2026_bracket(self) -> bool:
        groups = set(self.group_size_by_name.keys())
        if groups != set(FIFA_2026_GROUPS):
            return False
        return all(self.group_size_by_name.get(group_name) == 4 for group_name in FIFA_2026_GROUPS)

    def _simulate_fifa_2026_knockout(
        self,
        ranking: dict[str, list[int]],
        tables: dict[str, dict[int, TeamTableStats]],
    ) -> dict[str, list[int]]:
        third_place_assignment = self._assign_best_thirds_to_slots(self._rank_third_place_teams(ranking, tables)[:8])
        round_of_32_winners: dict[str, int] = {}
        summary: dict[str, list[int]] = {
            "round_of_16": [],
            "quarterfinal": [],
            "semifinal": [],
            "final": [],
            "champion": [],
        }

        for match_id, left_spec, right_spec in FIFA_2026_ROUND_OF_32:
            left_team_id = self._resolve_knockout_slot(left_spec, ranking, third_place_assignment)
            right_team_id = self._resolve_knockout_slot(right_spec, ranking, third_place_assignment)
            winner = self._simulate_knockout_match(left_team_id, right_team_id)
            round_of_32_winners[match_id] = winner
            summary["round_of_16"].append(winner)

        round_of_16_winners = self._simulate_named_round(FIFA_2026_ROUND_OF_16, round_of_32_winners, summary["quarterfinal"])
        quarterfinal_winners = self._simulate_named_round(FIFA_2026_QUARTERFINALS, round_of_16_winners, summary["semifinal"])
        semifinal_winners = self._simulate_named_round(FIFA_2026_SEMIFINALS, quarterfinal_winners, summary["final"])
        final_winner = self._simulate_knockout_match(semifinal_winners[FIFA_2026_FINAL[1]], semifinal_winners[FIFA_2026_FINAL[2]])
        summary["champion"].append(final_winner)
        return summary

    def _assign_best_thirds_to_slots(self, best_thirds: list[ThirdPlaceTeam]) -> dict[str, int]:
        grouped = {item.group_name: item.team_id for item in best_thirds}
        ranked_groups = [item.group_name for item in best_thirds]
        assignment: dict[str, int] = {}
        remaining_slots = list(FIFA_2026_THIRD_PLACE_SLOTS.keys())
        remaining_groups = ranked_groups[:]

        for slot_name in FIFA_2026_THIRD_PLACE_SLOTS:
            for group_name in remaining_groups:
                if group_name not in FIFA_2026_THIRD_PLACE_SLOTS[slot_name]:
                    continue
                next_groups = [item for item in remaining_groups if item != group_name]
                next_slots = [item for item in remaining_slots if item != slot_name]
                if self._can_complete_third_place_assignment(next_groups, next_slots):
                    assignment[slot_name] = grouped[group_name]
                    remaining_groups = next_groups
                    remaining_slots = next_slots
                    break
            else:
                raise ValueError("Unable to assign best third-placed teams to FIFA 2026 bracket slots")
        return assignment

    def _can_complete_third_place_assignment(self, remaining_groups: list[str], remaining_slots: list[str]) -> bool:
        if not remaining_groups:
            return True

        def search(slot_index: int, open_groups: set[str]) -> bool:
            if slot_index == len(remaining_slots):
                return not open_groups
            slot_name = remaining_slots[slot_index]
            candidates = [group_name for group_name in open_groups if group_name in FIFA_2026_THIRD_PLACE_SLOTS[slot_name]]
            for group_name in candidates:
                next_groups = set(open_groups)
                next_groups.remove(group_name)
                if search(slot_index + 1, next_groups):
                    return True
            return False

        return search(0, set(remaining_groups))

    def _resolve_knockout_slot(
        self,
        slot_spec: tuple[str, str, int] | tuple[str, str],
        ranking: dict[str, list[int]],
        third_place_assignment: dict[str, int],
    ) -> int:
        if slot_spec[0] == "group":
            _, group_name, position = slot_spec
            return ranking[group_name][position - 1]
        _, slot_name = slot_spec
        return third_place_assignment[slot_name]

    def _simulate_named_round(
        self,
        matches: tuple[tuple[str, str, str], ...],
        winners_by_match: dict[str, int],
        stage_bucket: list[int],
    ) -> dict[str, int]:
        stage_winners: dict[str, int] = {}
        for match_id, left_match_id, right_match_id in matches:
            winner = self._simulate_knockout_match(winners_by_match[left_match_id], winners_by_match[right_match_id])
            stage_winners[match_id] = winner
            stage_bucket.append(winner)
        return stage_winners

    def _simulate_generic_knockout(self, entrants: list[int]) -> dict[str, list[int]]:
        if not entrants:
            return {"champion": []}

        stage_labels = self._generic_stage_labels(len(entrants))
        summary: dict[str, list[int]] = {stage_label: entrants[:] if index == 0 else [] for index, stage_label in enumerate(stage_labels)}

        current_round = entrants[:]
        random.shuffle(current_round)
        for stage_label in stage_labels[1:]:
            winners: list[int] = []
            for index in range(0, len(current_round), 2):
                if index + 1 >= len(current_round):
                    winners.append(current_round[index])
                    continue
                winners.append(self._simulate_knockout_match(current_round[index], current_round[index + 1]))
            summary[stage_label] = winners[:]
            current_round = winners

        summary["champion"] = current_round[:1]
        return summary

    def _generic_stage_labels(self, entrant_count: int) -> list[str]:
        stage_map = {
            2: ["final"],
            4: ["semifinal", "final"],
            8: ["quarterfinal", "semifinal", "final"],
            16: ["round_of_16", "quarterfinal", "semifinal", "final"],
            32: ["round_of_32", "round_of_16", "quarterfinal", "semifinal", "final"],
        }
        return stage_map[self._target_bracket_size(entrant_count)]

    def _starting_stage_name(self, entrant_count: int) -> str:
        return self._generic_stage_labels(entrant_count)[0]

    def _target_bracket_size(self, total_teams: int) -> int:
        if total_teams >= 32:
            return 32
        if total_teams >= 16:
            return 16
        if total_teams >= 8:
            return 8
        if total_teams >= 4:
            return 4
        return 2

    def _simulate_knockout_match(self, left_team_id: int, right_team_id: int) -> int:
        left_strength = self.team_strengths.get(left_team_id, 1500.0)
        right_strength = self.team_strengths.get(right_team_id, 1500.0)
        expected_left = 1.0 / (1.0 + 10 ** ((right_strength - left_strength) / 400))
        return left_team_id if random.random() < expected_left else right_team_id

    def _sample_scoreline(self, prediction: Prediction) -> tuple[int, int]:
        entries: list[tuple[int, int, float]] = []
        total = 0.0
        for home_goals, away_map in prediction.score_matrix_json.items():
            if not isinstance(away_map, dict):
                continue
            for away_goals, probability in away_map.items():
                prob = float(probability)
                if prob <= 0:
                    continue
                entries.append((int(home_goals), int(away_goals), prob))
                total += prob

        if not entries:
            outcome = self._sample_outcome(prediction)
            if outcome == "home_win":
                return 1, 0
            if outcome == "away_win":
                return 0, 1
            return 1, 1

        roll = random.random() * total
        cumulative = 0.0
        for home_goals, away_goals, probability in entries:
            cumulative += probability
            if roll <= cumulative:
                return home_goals, away_goals
        last = entries[-1]
        return last[0], last[1]

    def _sample_outcome(self, prediction: Prediction) -> str:
        roll = random.random()
        if roll < float(prediction.home_win_prob):
            return "home_win"
        if roll < float(prediction.home_win_prob + prediction.draw_prob):
            return "draw"
        return "away_win"
