"""Generate presentation charts from the latest Module 3 and Module 4 HTML reports."""

from __future__ import annotations

import argparse
import html
import json
import re
import textwrap
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODULE3_REPORT = ROOT / "data/generated/module3_scenario_comparison.html"
DEFAULT_MODULE4_REPORT = ROOT / "data/generated/module4_scenario_policy_comparison.html"
DEFAULT_END_TO_END_REPORTS = (
    ROOT / "data/generated/end_to_end_hgb_trained_shock_drop_seed44.html",
    ROOT / "data/generated/end_to_end_hgb_trained_moving_hotspot_seed44.html",
    ROOT / "data/generated/end_to_end_hgb_trained_stable_seed44.html",
)
DEFAULT_OUTPUT_DIR = ROOT / "data/generated/presentation_charts"

BACKGROUND = "#F8FAFC"
TEXT = "#172033"
MUTED = "#5B6475"
GRID = "#D8DEE9"
HIGHLIGHT = "#2563EB"
OTHER = "#AAB4C3"


def _configure_font() -> None:
    installed = {font.name for font in font_manager.fontManager.ttflist}
    for candidate in ("Malgun Gothic", "Noto Sans CJK KR", "NanumGothic"):
        if candidate in installed:
            plt.rcParams["font.family"] = candidate
            break
    plt.rcParams["axes.unicode_minus"] = False


def _load_embedded_json(report_path: Path, element_id: str) -> dict:
    source = report_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf'<script[^>]*id="{re.escape(element_id)}"[^>]*>(.*?)</script>',
        re.DOTALL,
    )
    match = pattern.search(source)
    if match is None:
        raise ValueError(f"{report_path}에서 {element_id!r} 데이터를 찾지 못했습니다.")
    return json.loads(match.group(1))


def _load_end_to_end_json(report_path: Path) -> dict:
    source = report_path.read_text(encoding="utf-8")
    match = re.search(r"<pre>(.*?)</pre>", source, re.DOTALL)
    if match is None:
        raise ValueError(f"{report_path}에서 원본 평가 JSON을 찾지 못했습니다")
    return json.loads(html.unescape(match.group(1)))


def _wrapped(value: str, width: int = 18) -> str:
    return textwrap.fill(
        value,
        width=width,
        break_long_words=False,
        break_on_hyphens=True,
    )


def _save_figure(fig, output_dir: Path, stem: str) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = [output_dir / f"{stem}.png", output_dir / f"{stem}.svg"]
    fig.savefig(outputs[0], dpi=160, facecolor=BACKGROUND)
    fig.savefig(outputs[1], facecolor=BACKGROUND)
    plt.close(fig)
    return outputs


def create_module3_chart(report_path: Path, output_dir: Path) -> list[Path]:
    data = _load_embedded_json(
        report_path,
        "module3-scenario-comparison-data",
    )
    selected = data["best_model"]
    overall = sorted(
        data["model_results"],
        key=lambda item: item["validation_mae"]["mean"],
    )
    algorithms = [item["model"] for item in overall]
    overall_mae = [item["validation_mae"]["mean"] for item in overall]

    scenario_order = list(
        dict.fromkeys(item["scenario"] for item in data["scenario_results"])
    )
    by_scenario_algorithm = {
        (item["scenario"], item["model"]): item["validation_mae"]["mean"]
        for item in data["scenario_results"]
    }
    relative_gap = []
    for scenario in scenario_order:
        values = [by_scenario_algorithm[(scenario, algorithm)] for algorithm in algorithms]
        best = min(values)
        relative_gap.append([(value / best - 1.0) * 100.0 for value in values])

    fig = plt.figure(figsize=(16, 9), facecolor=BACKGROUND)
    grid = fig.add_gridspec(
        1,
        2,
        width_ratios=(0.85, 1.45),
        left=0.15,
        right=0.96,
        bottom=0.23,
        top=0.80,
        wspace=0.34,
    )
    bar_ax = fig.add_subplot(grid[0, 0])
    heat_ax = fig.add_subplot(grid[0, 1])

    fig.text(
        0.07,
        0.93,
        "Module 3 알고리즘 선택 근거",
        fontsize=28,
        fontweight="bold",
        color=TEXT,
    )
    fig.text(
        0.07,
        0.875,
        "7개 시나리오 × 3개 seed를 같은 비중으로 비교한 Validation MAE",
        fontsize=15,
        color=MUTED,
    )

    colors = [HIGHLIGHT if item == selected else OTHER for item in algorithms]
    positions = list(range(len(algorithms)))
    bars = bar_ax.barh(positions, overall_mae, color=colors, height=0.62)
    bar_ax.set_yticks(positions, [_wrapped(item, 22) for item in algorithms])
    bar_ax.invert_yaxis()
    bar_ax.set_xlim(0, max(overall_mae) * 1.24)
    bar_ax.set_xlabel("Validation MAE 평균  (낮을수록 좋음)", color=MUTED)
    bar_ax.set_title("전체 평균", loc="left", fontsize=18, fontweight="bold", color=TEXT)
    bar_ax.grid(axis="x", color=GRID, linewidth=0.8)
    bar_ax.set_axisbelow(True)
    for spine in bar_ax.spines.values():
        spine.set_visible(False)
    for label, algorithm in zip(bar_ax.get_yticklabels(), algorithms):
        label.set_color(HIGHLIGHT if algorithm == selected else TEXT)
        label.set_fontweight("bold" if algorithm == selected else "normal")
    for bar, value, algorithm in zip(bars, overall_mae, algorithms):
        bar_ax.text(
            value + max(overall_mae) * 0.025,
            bar.get_y() + bar.get_height() / 2,
            f"{value:.4f}",
            va="center",
            fontsize=12,
            fontweight="bold" if algorithm == selected else "normal",
            color=HIGHLIGHT if algorithm == selected else TEXT,
        )

    vmax = max(max(row) for row in relative_gap)
    image = heat_ax.imshow(
        relative_gap,
        cmap="RdYlGn_r",
        vmin=0,
        vmax=vmax,
        aspect="auto",
    )
    heat_ax.set_xticks(
        range(len(algorithms)),
        [_wrapped(item, 16) for item in algorithms],
        rotation=25,
        ha="right",
    )
    heat_ax.set_yticks(range(len(scenario_order)), scenario_order)
    heat_ax.set_title(
        "시나리오별 최저 MAE 대비 차이",
        loc="left",
        fontsize=18,
        fontweight="bold",
        color=TEXT,
    )
    for row_index, row in enumerate(relative_gap):
        for column_index, value in enumerate(row):
            heat_ax.text(
                column_index,
                row_index,
                f"{value:.1f}%",
                ha="center",
                va="center",
                fontsize=10,
                color="white" if value > vmax * 0.54 else TEXT,
                fontweight="bold" if value < 0.0001 else "normal",
            )
    for spine in heat_ax.spines.values():
        spine.set_visible(False)
    for label, algorithm in zip(heat_ax.get_xticklabels(), algorithms):
        if algorithm == selected:
            label.set_color(HIGHLIGHT)
            label.set_fontweight("bold")
    colorbar = fig.colorbar(image, ax=heat_ax, fraction=0.035, pad=0.025)
    colorbar.set_label("시나리오 최저 MAE보다 높은 비율 (%)", color=MUTED)

    fig.text(
        0.07,
        0.045,
        (
            f"선정: {selected}  |  전체 평균이 가장 낮으며, 시나리오별 상대 성능도 함께 표시"
            f"  |  출처: {report_path.name}"
        ),
        fontsize=11,
        color=MUTED,
    )
    return _save_figure(fig, output_dir, "module3_algorithm_selection")


def create_module4_chart(report_path: Path, output_dir: Path) -> list[Path]:
    data = _load_embedded_json(
        report_path,
        "module4-scenario-comparison-data",
    )
    scenarios = [item["scenario"] for item in data["scenario_results"]]
    first_results = data["scenario_results"][0]["policy_results"]
    policies = [
        (item["dispatch_strategy"], item["reposition_strategy"])
        for item in first_results
    ]

    improvements_by_scenario = []
    for scenario in data["scenario_results"]:
        policy_results = {
            (item["dispatch_strategy"], item["reposition_strategy"]): item
            for item in scenario["policy_results"]
        }
        baseline = policy_results[("nearest-idle", "none")]["metrics"][
            "mean_live_wait_seconds"
        ]
        improvements_by_scenario.append(
            [
                (
                    baseline
                    - policy_results[policy]["metrics"]["mean_live_wait_seconds"]
                )
                / baseline
                * 100.0
                for policy in policies
            ]
        )
    matrix = [
        [
            improvements_by_scenario[scenario_index][policy_index]
            for scenario_index in range(len(scenarios))
        ]
        for policy_index in range(len(policies))
    ]

    fig = plt.figure(figsize=(16, 9), facecolor=BACKGROUND)
    axis = fig.add_axes((0.30, 0.17, 0.63, 0.62))
    fig.text(
        0.06,
        0.93,
        "Module 4: 시나리오에 따라 유리한 정책이 달라짐",
        fontsize=28,
        fontweight="bold",
        color=TEXT,
    )
    fig.text(
        0.06,
        0.875,
        "nearest-idle + none 대비 평균 승객 대기시간 감소율 (%)",
        fontsize=15,
        color=MUTED,
    )

    vmax = max(max(row) for row in matrix)
    image = axis.imshow(matrix, cmap="Blues", vmin=0, vmax=vmax, aspect="auto")
    axis.set_xticks(range(len(scenarios)), scenarios, rotation=20, ha="right")
    policy_labels = [f"{dispatch}\n+ {reposition}" for dispatch, reposition in policies]
    axis.set_yticks(range(len(policies)), policy_labels)
    axis.tick_params(axis="both", labelsize=11, colors=TEXT)
    for spine in axis.spines.values():
        spine.set_visible(False)

    for row_index, row in enumerate(matrix):
        for column_index, value in enumerate(row):
            axis.text(
                column_index,
                row_index,
                f"{value:.1f}%",
                ha="center",
                va="center",
                fontsize=11,
                color="white" if value > vmax * 0.55 else TEXT,
                fontweight="bold" if value > 0 else "normal",
            )

    for column_index in range(len(scenarios)):
        column = [matrix[row_index][column_index] for row_index in range(len(policies))]
        best = max(column)
        if best <= 0.0001:
            continue
        for row_index, value in enumerate(column):
            if abs(value - best) <= 0.0001:
                axis.add_patch(
                    Rectangle(
                        (column_index - 0.5, row_index - 0.5),
                        1,
                        1,
                        fill=False,
                        edgecolor="#0F172A",
                        linewidth=2.4,
                    )
                )

    colorbar = fig.colorbar(image, ax=axis, fraction=0.03, pad=0.025)
    colorbar.set_label("평균 대기시간 감소율 (%)", color=MUTED)
    fig.text(
        0.06,
        0.075,
        (
            "굵은 테두리: 해당 시나리오의 최대 감소율  |  "
            "stable은 모든 정책이 동일  |  seed 44 대표 예시"
            f"  |  출처: {report_path.name}"
        ),
        fontsize=11,
        color=MUTED,
    )
    return _save_figure(fig, output_dir, "module4_scenario_policy_selection")


def create_end_to_end_chart(report_paths: tuple[Path, ...], output_dir: Path) -> list[Path]:
    data = [_load_end_to_end_json(path) for path in report_paths]
    scenario_order = ("shock-drop", "moving-hotspot", "stable")
    by_scenario = {item["scenario"]: item for item in data}
    if set(by_scenario) != set(scenario_order):
        raise ValueError(
            "end-to-end reports: expected shock-drop, moving-hotspot, and stable"
        )
    rows = [by_scenario[scenario] for scenario in scenario_order]
    labels = ["shock-drop", "moving-hotspot", "stable"]
    control_wait = [item["control_policy"]["mean_live_wait_seconds"] for item in rows]
    forecast_wait = [item["forecast_policy"]["mean_live_wait_seconds"] for item in rows]
    wait_saved = [
        item["forecast_policy"]["wait_seconds_saved_vs_control"] for item in rows
    ]
    reposition_commands = [
        item["forecast_policy"]["reposition_commands"] for item in rows
    ]
    reposition_distance = [
        item["forecast_policy"]["reposition_distance_m"] for item in rows
    ]

    fig = plt.figure(figsize=(16, 9), facecolor=BACKGROUND)
    axis = fig.add_axes((0.10, 0.26, 0.55, 0.53))
    summary = fig.add_axes((0.68, 0.25, 0.29, 0.55))
    fig.text(
        0.06,
        0.93,
        "종단 평가: 시나리오에 따른 재배치 동작",
        fontsize=28,
        fontweight="bold",
        color=TEXT,
    )
    fig.text(
        0.06,
        0.875,
        "HGB + global-min-cost + forecast-surplus-greedy · seed 44 · 5분마다 재계산",
        fontsize=15,
        color=MUTED,
    )

    positions = list(range(len(labels)))
    height = 0.30
    control_bars = axis.barh(
        [position - height / 2 for position in positions],
        control_wait,
        height=height,
        color=OTHER,
        label="재배치 없음",
    )
    forecast_bars = axis.barh(
        [position + height / 2 for position in positions],
        forecast_wait,
        height=height,
        color=HIGHLIGHT,
        label="예측 기반 재배치",
    )
    axis.set_yticks(positions, labels)
    axis.invert_yaxis()
    axis.set_xlim(0, max(control_wait) * 1.18)
    axis.set_xlabel("평균 승객 대기시간 (초) · 낮을수록 좋음", color=MUTED)
    axis.set_title("동일 시나리오의 대조군 비교", loc="left", fontsize=18, fontweight="bold", color=TEXT)
    axis.grid(axis="x", color=GRID, linewidth=0.8)
    axis.set_axisbelow(True)
    axis.legend(frameon=False, loc="lower right")
    for spine in axis.spines.values():
        spine.set_visible(False)
    for bars in (control_bars, forecast_bars):
        for bar in bars:
            value = bar.get_width()
            axis.text(
                value + max(control_wait) * 0.018,
                bar.get_y() + bar.get_height() / 2,
                f"{value:.2f}s",
                va="center",
                fontsize=12,
                color=TEXT,
            )

    summary.axis("off")
    summary.set_title("재배치 결과", loc="left", fontsize=18, fontweight="bold", color=TEXT)
    summary.text(0.00, 0.91, "시나리오", color=MUTED, fontsize=11)
    summary.text(0.68, 0.91, "명령 / 거리", color=MUTED, fontsize=11, ha="center")
    summary.text(1.00, 0.91, "총 대기 절감", color=MUTED, fontsize=11, ha="right")
    for index, (label, commands, distance, saved) in enumerate(
        zip(labels, reposition_commands, reposition_distance, wait_saved)
    ):
        y = 0.75 - index * 0.27
        summary.axhline(y + 0.12, color=GRID, linewidth=0.8)
        summary.text(0.00, y, label, color=TEXT, fontsize=12, fontweight="bold")
        summary.text(
            0.68,
            y,
            f"{commands}회 / {distance:.0f}m",
            color=TEXT,
            fontsize=13,
            ha="center",
        )
        summary.text(
            1.00,
            y,
            f"{saved:.0f}초",
            color=HIGHLIGHT if saved > 0 else MUTED,
            fontsize=13,
            fontweight="bold" if saved > 0 else "normal",
            ha="right",
        )

    fig.text(
        0.06,
        0.075,
        "수요 변화가 있을 때는 재배치가 실행되었고, stable에서는 불필요한 재배치를 수행하지 않았습니다.",
        fontsize=12,
        color=MUTED,
    )
    return _save_figure(fig, output_dir, "end_to_end_scenario_comparison")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Module 3·4 HTML 보고서에서 발표용 그래프를 새로 생성합니다."
    )
    parser.add_argument("--module3-report", type=Path, default=DEFAULT_MODULE3_REPORT)
    parser.add_argument("--module4-report", type=Path, default=DEFAULT_MODULE4_REPORT)
    parser.add_argument(
        "--end-to-end-reports",
        type=Path,
        nargs=3,
        default=DEFAULT_END_TO_END_REPORTS,
        metavar=("SHOCK_DROP", "MOVING_HOTSPOT", "STABLE"),
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    _configure_font()
    outputs = [
        *create_module3_chart(args.module3_report, args.output_dir),
        *create_module4_chart(args.module4_report, args.output_dir),
        *create_end_to_end_chart(tuple(args.end_to_end_reports), args.output_dir),
    ]
    for output in outputs:
        print(output)


if __name__ == "__main__":
    main()
