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
from matplotlib.patches import Circle, FancyBboxPatch, Rectangle


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODULE3_REPORT = ROOT / "data/generated/example_module3_scenario_comparison.html"
DEFAULT_MODULE4_REPORT = ROOT / "data/generated/example_module4_scenario_policy_comparison.html"
DEFAULT_END_TO_END_REPORTS = (
    ROOT / "data/generated/example_end_to_end_hgb_trained_shock_drop_seed44.html",
    ROOT / "data/generated/example_end_to_end_hgb_trained_moving_hotspot_seed44.html",
    ROOT / "data/generated/example_end_to_end_hgb_trained_stable_seed44.html",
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
    selected = by_scenario["shock-drop"]
    control = selected["control_policy"]
    forecast = selected["forecast_policy"]
    fig = plt.figure(figsize=(16, 9), facecolor=BACKGROUND)
    fig.text(
        0.06,
        0.93,
        "옵션 기반 종단 평가 보고서",
        fontsize=28,
        fontweight="bold",
        color=TEXT,
    )
    fig.text(
        0.06,
        0.875,
        "시나리오와 seed를 지정해 Module 1–4 실행 결과를 동일한 HTML 형식으로 확인",
        fontsize=15,
        color=MUTED,
    )

    def rounded(x, y, width, height, *, face, edge=GRID, radius=0.012, linewidth=1.0):
        patch = FancyBboxPatch(
            (x, y),
            width,
            height,
            boxstyle=f"round,pad=0.006,rounding_size={radius}",
            transform=fig.transFigure,
            facecolor=face,
            edgecolor=edge,
            linewidth=linewidth,
        )
        fig.add_artist(patch)
        return patch

    panel_x, panel_y, panel_w, panel_h = 0.055, 0.17, 0.25, 0.63
    rounded(panel_x, panel_y, panel_w, panel_h, face="#FFFFFF")
    fig.text(panel_x + 0.025, panel_y + panel_h - 0.055, "실행 옵션", fontsize=18, fontweight="bold", color=TEXT)
    option_rows = (
        ("scenario", "shock-drop"),
        ("seed", "44"),
        ("algorithm", "HGB · scenario train"),
        ("dispatch", "global-min-cost"),
        ("reposition", "forecast-surplus-greedy"),
    )
    row_y = panel_y + panel_h - 0.125
    for label, value in option_rows:
        fig.text(panel_x + 0.025, row_y + 0.038, label, fontsize=10, color=MUTED)
        rounded(
            panel_x + 0.025,
            row_y - 0.006,
            panel_w - 0.05,
            0.048,
            face=BACKGROUND,
            edge=GRID,
            radius=0.007,
        )
        fig.text(panel_x + 0.038, row_y + 0.010, value, fontsize=11.5, color=TEXT)
        row_y -= 0.088
    rounded(
        panel_x + 0.025,
        panel_y + 0.035,
        panel_w - 0.05,
        0.058,
        face=HIGHLIGHT,
        edge=HIGHLIGHT,
        radius=0.009,
    )
    fig.text(
        panel_x + panel_w / 2,
        panel_y + 0.055,
        "종단 보고서 생성",
        fontsize=12,
        color="#FFFFFF",
        ha="center",
        fontweight="bold",
    )

    browser_x, browser_y, browser_w, browser_h = 0.345, 0.17, 0.60, 0.63
    rounded(browser_x, browser_y, browser_w, browser_h, face="#FFFFFF", radius=0.014)
    chrome_h = 0.065
    rounded(
        browser_x,
        browser_y + browser_h - chrome_h,
        browser_w,
        chrome_h,
        face="#EEF2F7",
        edge="#EEF2F7",
        radius=0.014,
    )
    for index, color in enumerate(("#EF4444", "#F59E0B", "#22C55E")):
        fig.add_artist(
            Circle(
                (browser_x + 0.023 + index * 0.018, browser_y + browser_h - 0.032),
                0.006,
                transform=fig.transFigure,
                facecolor=color,
                edgecolor="none",
            )
        )
    rounded(
        browser_x + 0.09,
        browser_y + browser_h - 0.049,
        browser_w - 0.12,
        0.033,
        face="#FFFFFF",
        edge=GRID,
        radius=0.008,
    )
    fig.text(
        browser_x + 0.105,
        browser_y + browser_h - 0.038,
        ".../example_end_to_end_hgb_trained_shock_drop_seed44.html",
        fontsize=9.5,
        color=MUTED,
    )

    content_x = browser_x + 0.03
    content_top = browser_y + browser_h - chrome_h - 0.035
    fig.text(content_x, content_top, "Module 1–4 정책 비교 실험", fontsize=18, fontweight="bold", color=TEXT)
    fig.text(
        content_x,
        content_top - 0.035,
        "단일 합성 시나리오에서 선택 정책과 대조군의 실행 결과를 확인합니다.",
        fontsize=10,
        color=MUTED,
    )
    cards = (
        ("알고리즘", "hist-gradient-boosting-poisson"),
        ("시나리오", f"{selected['scenario']} · seed {selected['seed']}"),
        ("H1 forecast MAE", f"{selected['forecast_h1_mae']:.3f}"),
    )
    card_y = content_top - 0.125
    card_gap = 0.012
    card_w = (browser_w - 0.06 - card_gap * 2) / 3
    for index, (label, value) in enumerate(cards):
        card_x = content_x + index * (card_w + card_gap)
        rounded(card_x, card_y, card_w, 0.078, face=BACKGROUND, edge=BACKGROUND, radius=0.008)
        fig.text(card_x + 0.012, card_y + 0.050, label, fontsize=8.5, color=MUTED)
        fig.text(card_x + 0.012, card_y + 0.021, value, fontsize=9.5, color=TEXT, fontweight="bold")

    table_x, table_y = content_x, browser_y + 0.105
    table_w, table_h = browser_w - 0.06, 0.225
    fig.text(table_x, table_y + table_h + 0.025, "정책 비교", fontsize=13, fontweight="bold", color=TEXT)
    rounded(table_x, table_y, table_w, table_h, face="#FFFFFF", edge=GRID, radius=0.006)
    columns = (table_x + 0.015, table_x + table_w * 0.60, table_x + table_w - 0.015)
    fig.text(columns[0], table_y + table_h - 0.035, "Metric", fontsize=9, color=MUTED)
    fig.text(columns[1], table_y + table_h - 0.035, "global-min-cost", fontsize=8.5, color=MUTED, ha="right")
    fig.text(columns[2], table_y + table_h - 0.035, "forecast-surplus-greedy", fontsize=8.5, color=MUTED, ha="right")
    metrics = (
        ("Completed live calls", control["completed_live_calls"], forecast["completed_live_calls"]),
        ("Mean live wait (s)", control["mean_live_wait_seconds"], forecast["mean_live_wait_seconds"]),
        ("Reposition commands", control["reposition_commands"], forecast["reposition_commands"]),
        ("Reposition distance (m)", control["reposition_distance_m"], forecast["reposition_distance_m"]),
    )
    metric_y = table_y + table_h - 0.075
    for label, left, right in metrics:
        fig.add_artist(
            Rectangle(
                (table_x + 0.012, metric_y - 0.010),
                table_w - 0.024,
                0.001,
                transform=fig.transFigure,
                facecolor=GRID,
                edgecolor="none",
            )
        )
        fig.text(columns[0], metric_y - 0.033, label, fontsize=9, color=TEXT)
        fig.text(columns[1], metric_y - 0.033, f"{left:.2f}", fontsize=9, color=TEXT, ha="right")
        fig.text(columns[2], metric_y - 0.033, f"{right:.2f}", fontsize=9, color=TEXT, ha="right")
        metric_y -= 0.043

    fig.text(0.055, 0.095, "생성된 보고서", fontsize=11, color=MUTED)
    filenames = tuple(path.name for path in report_paths)
    file_x = 0.155
    for filename in filenames:
        width = 0.235 if "moving_hotspot" in filename else 0.205
        rounded(file_x, 0.073, width, 0.045, face="#E8F0FE", edge="#E8F0FE", radius=0.012)
        fig.text(file_x + width / 2, 0.089, filename, fontsize=8.5, color=HIGHLIGHT, ha="center")
        file_x += width + 0.015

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
