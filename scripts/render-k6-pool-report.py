"""Plot the Hikari pool comparisons recorded by the k6 diagnostics."""
import argparse
import json
import os
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
from matplotlib import font_manager, pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, FuncFormatter


INK = '#15243a'
MUTED = '#506178'
GRID = '#dce5ef'
COLORS = ('#4b586c', '#174ca8')
THRESHOLD = '#a04934'


def configure_font():
    windows_fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    for name in ('malgun.ttf', 'malgunbd.ttf'):
        font_path = windows_fonts / name
        if font_path.is_file():
            font_manager.fontManager.addfont(str(font_path))
    installed_fonts = {font.name for font in font_manager.fontManager.ttflist}
    korean_font = next((font for font in ('Malgun Gothic', 'Noto Sans CJK KR') if font in installed_fonts), None)
    if korean_font is None:
        raise SystemExit('Install Malgun Gothic or Noto Sans CJK KR to render the Korean labels.')
    plt.rcParams.update({
        'font.family': korean_font,
        'axes.unicode_minus': False,
        'figure.facecolor': 'white',
        'savefig.facecolor': 'white',
    })


def style_axis(ax, rates, unit):
    ax.set_xlim(-0.55, len(rates) - 0.45)
    ax.set_xticks(range(len(rates)), [f'{rate:,}건/초' for rate in rates])
    ax.set_ylabel(unit, fontsize=10, color=MUTED, labelpad=10)
    ax.tick_params(axis='both', labelsize=10, colors=MUTED, length=0, pad=7)
    ax.grid(axis='y', color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:,.0f}'))
    for spine in ax.spines.values():
        spine.set_visible(False)


def latency_chart(ax, rounds, summary, rates, pools, p95_limit):
    largest_p95 = max(row['maxWorstUserP95Ms'] for row in summary.values())
    log_scale = largest_p95 > 3 * p95_limit
    if log_scale:
        ax.set_yscale('log')
        ax.set_ylim(10, max(1_000, largest_p95 * 1.45))
        ax.yaxis.set_major_locator(FixedLocator([10, 20, 50, 100, 200, 500, 1_000]))
    else:
        ax.set_ylim(0, max(p95_limit, largest_p95) * 1.15)
    style_axis(ax, rates, 'ms · 로그 축' if log_scale else 'ms')
    ax.axhline(p95_limit, color=THRESHOLD, linestyle='--', linewidth=1)
    ax.text(0.99, p95_limit, f' {p95_limit:g} ms 기준 ', transform=ax.get_yaxis_transform(),
            ha='right', va='center', color=THRESHOLD, fontsize=9, backgroundcolor='white')

    for group, rate in enumerate(rates):
        for pool, color, offset, marker in zip(pools, COLORS, (-0.18, 0.18), ('o', 's'), strict=True):
            p95 = [max(user['p95Ms'] for user in trial['users']) for trial in rounds
                   if trial['metaPoolSize'] == pool and trial['targetRps'] == rate]
            center = group + offset
            positions = [center + 0.048 * (index - (len(p95) - 1) / 2) for index in range(len(p95))]
            ax.scatter(positions, p95, marker=marker, s=35, color=color, edgecolor='white', linewidth=0.65, zorder=3)
            top = summary[pool, rate]['maxWorstUserP95Ms']
            ax.annotate(f'{top:.4g}', (center, top), xytext=(0, 8), textcoords='offset points',
                        ha='center', va='bottom', fontsize=11, color=color, weight='bold')


def waiting_chart(ax, summary, rates, pools):
    style_axis(ax, rates, '대기 요청 수')
    ax.set_ylim(0, max(row['maxMetaWaiting'] for row in summary.values()) * 1.22 + 1)
    for pool, color, offset in zip(pools, COLORS, (-0.16, 0.16), strict=True):
        peak = [summary[pool, rate]['maxMetaWaiting'] for rate in rates]
        bars = ax.bar([group + offset for group in range(len(rates))], peak, width=0.25, color=color, zorder=3)
        ax.bar_label(bars, padding=5, color=color, fontsize=11, weight='bold')


def outcome_table(fig, summary, rates, pools):
    ax = fig.add_axes([0.075, 0.105, 0.87, 0.18])
    ax.set_axis_off()
    ax.axhspan(0.72, 1.0, color='#eef3f9')
    ax.text(0.025, 0.86, '목표 요청률', ha='left', va='center', fontsize=10, color=INK, weight='bold')
    for pool, x, color in zip(pools, (0.52, 0.83), COLORS, strict=True):
        ax.text(x, 0.86, f'풀 {pool}개 · 통과 / 최저 성공률', ha='center', va='center',
                fontsize=10, color=color, weight='bold')
    for row_index, rate in enumerate(rates):
        top = 0.72 - row_index * 0.36
        ax.axhline(top - 0.36, color=GRID, linewidth=0.8)
        ax.text(0.025, top - 0.18, f'{rate:,}건/초', ha='left', va='center', fontsize=11, color=INK, weight='bold')
        for pool, x, color in zip(pools, (0.52, 0.83), COLORS, strict=True):
            row = summary[pool, rate]
            label = f'{row["passedRounds"]}/{row["totalRounds"]}회  /  {row["minUserSuccessPercent"]:.2f}%'
            ax.text(x, top - 0.18, label, ha='center', va='center', fontsize=11, color=color)


def render(comparison, subtitle, output):
    workload = comparison['workload']
    rates = workload['rates']
    summary = {(row['metaPoolSize'], row['targetRps']): row for row in comparison['summary']}
    pools = sorted({pool for pool, _ in summary})
    fig = plt.figure(figsize=(11.4, 6.5))
    fig.text(0.075, 0.93, f'메타 DB 연결 풀 {pools[0]}개와 {pools[1]}개',
             color=INK, weight='bold', fontsize=24)
    fig.text(0.075, 0.873, f'{subtitle} · 로컬 C · 회차당 {workload["stageSeconds"]}초',
             color=MUTED, fontsize=11)
    handles = [Line2D([], [], marker=marker, color=color, linestyle='none', markersize=7, label=f'풀 {pool}개')
               for pool, marker, color in zip(pools, ('o', 's'), COLORS, strict=True)]
    fig.legend(handles=handles, loc='upper right', bbox_to_anchor=(0.955, 0.912),
               frameon=False, ncol=2, fontsize=11, labelcolor=INK)

    fig.text(0.075, 0.802, '회차별 응답 지연 p95', fontsize=15, weight='bold', color=INK)
    fig.text(0.075, 0.769, '각 점은 두 사용자 중 높은 p95 · 숫자는 그룹 최댓값', fontsize=9.3, color=MUTED)
    fig.text(0.54, 0.802, '메타 DB 연결 대기', fontsize=15, weight='bold', color=INK)
    fig.text(0.54, 0.769, 'JMX 표본에서 동시에 대기 중인 요청의 최댓값', fontsize=9.3, color=MUTED)
    latency_chart(fig.add_axes([0.123, 0.365, 0.345, 0.36]), comparison['rounds'], summary,
                  rates, pools, workload['p95LimitMs'])
    waiting_chart(fig.add_axes([0.596, 0.365, 0.35, 0.36]), summary, rates, pools)
    outcome_table(fig, summary, rates, pools)
    fig.text(0.075, 0.052, f'통과 기준 · 두 사용자 모두 p95 {workload["p95LimitMs"]} ms 이하, '
             f'성공률 {workload["minSuccessPercent"]}% 이상', fontsize=9, color=MUTED)
    fig.savefig(output, dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('measurements', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    data = json.loads(args.measurements.read_text(encoding='utf-8'))
    configure_font()
    args.output.mkdir(parents=True, exist_ok=True)
    for key, suffix, title in (('diagnosis', 'diagnosis', 'k6 병목 진단'),
                              ('defaultValidation', 'validation', 'k6 기본값 검증')):
        render(data['comparisons'][key], title, args.output / f'{args.measurements.stem}-{suffix}.png')


if __name__ == '__main__':
    main()
