"""Render monochrome figures for the remote C metadata-pool benchmark."""

import argparse
import json
import os
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
from matplotlib import font_manager, pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator


POOLS = (3, 16)
RATES = (500, 750)
STYLES = (('-', 'o'), ('--', 's'))


def configure_font():
    windows_fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    for name in ('malgun.ttf', 'malgunbd.ttf'):
        path = windows_fonts / name
        if path.is_file():
            font_manager.fontManager.addfont(str(path))
    installed = {font.name for font in font_manager.fontManager.ttflist}
    font = next((name for name in ('Malgun Gothic', 'Noto Sans CJK KR') if name in installed), None)
    if font is None:
        raise SystemExit('Install Malgun Gothic or Noto Sans CJK KR for Korean labels.')
    plt.rcParams.update({'font.family': font, 'axes.unicode_minus': False, 'figure.facecolor': 'white'})


def field(*keys):
    def get(row):
        for key in keys:
            row = row[key]
        return row
    return get


def panel(ax, results, title, unit, get, limit=None, minimum=0):
    values = [get(results[pool, rate]) for pool in POOLS for rate in RATES]
    ax.set_title(title, loc='left', fontsize=12, fontweight='bold', pad=10)
    ax.set_ylabel(unit, fontsize=10)
    ax.set_xlim(465, 785)
    ax.set_xticks(RATES, ['500건/초', '750건/초'])
    ax.set_ylim(minimum, max([*values, limit or 0]) * 1.08)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
    ax.grid(axis='y', color='0.80', linewidth=0.65)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, labelsize=10, pad=5)
    for spine in ('top', 'right', 'left'):
        ax.spines[spine].set_visible(False)
    ax.spines['bottom'].set_color('0.6')
    if limit is not None:
        ax.axhline(limit, color='0.45', linestyle=':', linewidth=1.2)
        ax.annotate(f'{limit:g}{unit} 기준', (774, limit), xytext=(-2, -5), textcoords='offset points',
                    ha='right', va='top', fontsize=9, color='0.25',
                    bbox={'facecolor': 'white', 'edgecolor': 'none', 'pad': 1.1})
    for pool, (line, marker) in zip(POOLS, STYLES, strict=True):
        ax.plot(RATES, [get(results[pool, rate]) for rate in RATES], color='black', linestyle=line,
                linewidth=1.75, marker=marker, markersize=6, markerfacecolor='white', markeredgewidth=1.45)


def make_figure(results, title, description, panels, note, path):
    rows = len(panels) // 2
    height = 2.35 * rows + 1.47
    fig, axes = plt.subplots(rows, 2, figsize=(10.1, height), squeeze=False)
    fig.subplots_adjust(left=.116, right=.966, bottom=.62 / height, top=1 - 1.42 / height,
                        hspace=.66, wspace=.34)
    fig.text(.064, 1 - .40 / height, title, fontsize=20, color='black', weight='bold')
    fig.text(.064, 1 - .79 / height, description, fontsize=10, color='0.25')
    handles = [Line2D([], [], color='black', linestyle=line, marker=marker, markerfacecolor='white',
                      label=f'메타 풀 {pool}개', linewidth=1.75)
               for pool, (line, marker) in zip(POOLS, STYLES, strict=True)]
    fig.legend(handles=handles, loc='upper right', ncol=2, frameon=False,
               fontsize=10, bbox_to_anchor=(.974, 1 - .62 / height))
    for ax, args in zip(axes.flat, panels, strict=True):
        panel(ax, results, *args)
    fig.text(.064, .21 / height, note, fontsize=9, color='0.24')
    fig.savefig(path, dpi=190)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('measurements', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    data = json.loads(args.measurements.read_text(encoding='utf-8'))
    if data['coverage'] != {'appPc': 16, 'remotePc': 16}:
        parser.error('All 16 measurement windows must have resource samples from both PCs.')
    rows = {(row['poolSize'], row['targetRps']): row for row in data['summary']}
    args.output.mkdir(parents=True, exist_ok=True)
    configure_font()

    def output(suffix):
        return args.output / f'{args.measurements.stem}-{suffix}.png'

    make_figure(rows, '원격 C 환경의 주문 조회 성능', '500·750건/초 · 메타 풀별 20초 × 4회', [
        ('A 사용자 최고 p95', 'ms', field('byUser', '1', 'maxP95Ms'), 50),
        ('원격 C 사용자 최고 p95', 'ms', field('byUser', '3', 'maxP95Ms'), 50),
        ('전체 성공률', '%', field('aggregateSuccessPercent'), 99, 40),
        ('원격 C 사용자 성공률', '%', field('byUser', '3', 'successPercent'), 99, 40),
    ], 'p95는 4회 중 최댓값, 성공률은 예약 요청 대비 HTTP 200 비율이다. 통과 판정은 회차별이다.', output('requests'))

    meta = ('appPc', 'containers', 'meta-db')
    remote = ('remotePc', 'containers', 'shard-c')
    make_figure(rows, '메타 DB와 원격 C의 CPU·메모리', '같은 조회 부하에서 컨테이너별 비교', [
        ('메타 DB CPU 시간', '초 / 회차', field(*meta, 'cpuSecondsPerRound')),
        ('원격 C CPU 시간', '초 / 회차', field(*remote, 'cpuSecondsPerRound')),
        ('메타 DB 메모리', 'MiB', field(*meta, 'memoryMiB')),
        ('원격 C 메모리', 'MiB', field(*remote, 'memoryMiB')),
    ], 'CPU는 20초 회차당 누적 시간이다. 메모리는 비활성 파일 캐시를 뺀 값이다. 두 값 모두 회차 중앙값을 표시했다.', output('compute'))

    app = ('appPc', 'host')
    friend = ('remotePc', 'host')
    make_figure(rows, '두 PC의 디스크 활동과 읽기·쓰기', 'Windows 물리 디스크 카운터', [
        ('앱 PC 디스크 활동 시간', '%', field(*app, 'diskBusyPercent')),
        ('원격 PC 디스크 활동 시간', '%', field(*friend, 'diskBusyPercent')),
        ('앱 PC 디스크 읽기', 'MiB/s', field(*app, 'diskReadMiBps')),
        ('원격 PC 디스크 읽기', 'MiB/s', field(*friend, 'diskReadMiBps')),
        ('앱 PC 디스크 쓰기', 'MiB/s', field(*app, 'diskWriteMiBps')),
        ('원격 PC 디스크 쓰기', 'MiB/s', field(*friend, 'diskWriteMiBps')),
    ], 'PC 전체의 회차별 평균을 요약했다. 두 DB 컨테이너의 본측정 블록 I/O 증가량은 0 KiB였다.', output('disk'))


if __name__ == '__main__':
    main()
