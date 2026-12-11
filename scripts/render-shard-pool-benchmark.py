import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import SymLogNorm


COLORS = {'local': '#24605e', 'remote': '#a34625'}
LABELS = {'local': '로컬 C', 'remote': '원격 C'}
MARKERS = {'local': 'o', 'remote': 's'}
GRID = '#dfe6ea'
INK = '#17252d'
POOL_NAMES = ('shard-a-pool', 'shard-b-pool', 'shard-c-pool', 'meta-pool')


def style(font):
    if font.exists():
        font_manager.fontManager.addfont(str(font))
        plt.rcParams['font.family'] = font_manager.FontProperties(fname=font).get_name()
    plt.rcParams.update({'axes.spines.top': False, 'axes.spines.right': False, 'axes.labelcolor': INK,
                         'axes.titlecolor': INK, 'axes.edgecolor': GRID, 'xtick.color': INK, 'ytick.color': INK,
                         'text.color': INK, 'font.size': 11, 'axes.unicode_minus': False})


def plot_comparison(data, target):
    stages = data['summary']
    rates = [stage['targetRps'] for stage in stages]
    fig, axes = plt.subplots(2, 2, figsize=(10, 6.1))
    fig.subplots_adjust(left=0.105, right=0.972, top=0.87, bottom=0.095, wspace=0.35, hspace=0.62)
    fig.suptitle('로컬 C와 원격 C의 주문 조회', fontweight='bold', fontsize=19, x=0.1, ha='left')
    metrics = (
        ('성공 처리량', '성공 건/초', lambda row: row['medianSuccessRps']),
        ('전체 p95', '밀리초', lambda row: row['medianP95Ms']),
        ('시작하지 못한 요청', '두 회차 합계(건)', lambda row: row['counts']['dropped']),
        ('C 사용자 p95', '밀리초', lambda row: row['byShard']['c']['medianP95Ms']),
    )
    for ax, (title, units, metric) in zip(axes.flat, metrics):
        ax.set_title(title, loc='left', fontweight='bold', pad=7)
        ax.set_ylabel(units)
        ax.set_xlabel('목표 요청률(건/초)')
        ax.set_xticks(rates)
        ax.grid(axis='y', color=GRID, linewidth=0.7)
        ax.set_axisbelow(True)
        for side in LABELS:
            ax.plot(rates, [metric(row[side]) for row in stages], label=LABELS[side], color=COLORS[side],
                    linestyle='-' if side == 'local' else '--', marker=MARKERS[side], linewidth=2, markersize=5.5)
        ax.set_ylim(bottom=0)
    axes[0, 0].plot(rates, rates, linestyle=':', color='#57636b', linewidth=1.2, label='목표')
    axes[0, 0].legend(loc='upper left', frameon=False, fontsize=9)
    if not any(row[side]['counts']['dropped'] for row in stages for side in LABELS):
        axes[1, 0].set_ylim(-0.08, 1.08)
        axes[1, 0].set_yticks((0, 1))
        axes[1, 0].text(0.5, 0.54, '모든 회차 0건', transform=axes[1, 0].transAxes,
                        ha='center', va='center', color=INK, fontsize=11)
    axes[1, 1].axhline(50, linestyle=':', color='#57636b', linewidth=1.2)
    axes[1, 1].set_ylim(top=max(55, axes[1, 1].get_ylim()[1]))
    axes[1, 1].annotate('50 ms 기준', (rates[0], 50), xytext=(2, 3), textcoords='offset points', fontsize=9)
    fig.savefig(target, dpi=180, facecolor='white')
    plt.close(fig)


def plot_waiting(data, target):
    stages = data['summary']
    rates = [stage['targetRps'] for stage in stages]
    values = {side: [[row[side]['pools'][pool]['peakWaiting'] for row in stages] for pool in POOL_NAMES]
              for side in LABELS}
    ceiling = max(value for matrix in values.values() for row in matrix for value in row)
    norm = SymLogNorm(linthresh=1, vmin=0, vmax=max(2, ceiling))
    fig, axes = plt.subplots(1, 2, figsize=(10, 6.1), sharey=True)
    fig.subplots_adjust(left=0.095, right=0.96, top=0.72, bottom=0.24, wspace=0.14)
    fig.suptitle('샤드별 JDBC 연결 대기', fontweight='bold', fontsize=19, x=0.1, ha='left', y=0.88)
    fig.text(0.1, 0.79, '각 칸은 같은 부하의 두 회차에서 관측된 최대 대기 스레드 수', fontsize=11)
    for ax, side in zip(axes, LABELS):
        image = ax.imshow(values[side], norm=norm, cmap='YlGnBu', aspect='auto', interpolation='none')
        ax.set_title(LABELS[side], fontweight='bold', pad=11)
        ax.set_xticks(range(len(rates)), labels=rates)
        ax.set_yticks(range(len(POOL_NAMES)), labels=('A', 'B', 'C', '메타'))
        ax.set_xlabel('목표 요청률(건/초)')
        ax.tick_params(length=0)
        for row, counts in enumerate(values[side]):
            for column, value in enumerate(counts):
                ax.text(column, row, str(value), color='white' if norm(value) > 0.63 else INK,
                        ha='center', va='center', fontweight='bold', fontsize=12)
    ticks = sorted({value for value in (0, 1, 5, 20, max(2, ceiling)) if value <= max(2, ceiling)})
    fig.colorbar(image, ax=list(axes), location='bottom', fraction=0.095, pad=0.31,
                 label='대기 스레드 수', ticks=ticks, format='%d')
    fig.savefig(target, dpi=180, facecolor='white')
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description='Render the k6 performance and JDBC wait figures.')
    parser.add_argument('report', type=Path)
    parser.add_argument('image_dir', type=Path)
    parser.add_argument('--font', type=Path, default=Path('C:/Windows/Fonts/malgun.ttf'))
    args = parser.parse_args()
    data = json.loads(args.report.read_text(encoding='utf-8'))
    args.image_dir.mkdir(parents=True, exist_ok=True)
    style(args.font)
    plot_comparison(data, args.image_dir / '2026-12-12-k6-shard-pool-performance.png')
    plot_waiting(data, args.image_dir / '2026-12-12-k6-shard-pool-waiting.png')


if __name__ == '__main__':
    main()
