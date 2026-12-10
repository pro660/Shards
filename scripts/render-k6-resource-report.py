"""Render the k6 performance and resource figures from a joined measurement JSON."""
import argparse
import json
import os
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
from matplotlib import font_manager
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter

parser = argparse.ArgumentParser()
parser.add_argument('measurements', type=Path)
parser.add_argument('output', type=Path)
parser.add_argument('--focus', type=int, default=750)
args = parser.parse_args()

data = json.loads(args.measurements.read_text(encoding='utf-8'))
before, after = [phase['rates'] for phase in data['phases']]
rates = [row['targetRps'] for row in before]
assert rates == [row['targetRps'] for row in after]
focus = args.focus
if focus not in rates:
    parser.error('--focus must be one of the measured request rates.')
focus_rows = [next(row for row in stage if row['targetRps'] == focus) for stage in (before, after)]
labels = ['A·B', 'A·B + 로컬 C']
ink, muted, grid = '#15243a', '#53657d', '#e4ebf4'
base, accent, target = '#4b586c', '#164caf', '#a04934'
colors = (base, accent)
db_colors = {'meta-db':'#7569a9', 'shard-a':'#176473', 'shard-b':'#7a694e', 'shard-c':'#184fb6'}
db_names = {'meta-db':'메타', 'shard-a':'A', 'shard-b':'B', 'shard-c':'C'}
db_markers = {'meta-db':'d', 'shard-a':'o', 'shard-b':'^', 'shard-c':'s'}

font_dir = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
for file in ('malgun.ttf', 'malgunbd.ttf'):
    if (font_dir / file).is_file():
        font_manager.fontManager.addfont(str(font_dir / file))
installed_fonts = {font.name for font in font_manager.fontManager.ttflist}
plt.rcParams.update({
    'font.family': next((name for name in ('Malgun Gothic', 'Noto Sans CJK KR') if name in installed_fonts), 'DejaVu Sans'),
    'axes.unicode_minus':False, 'figure.facecolor':'white', 'savefig.facecolor':'white'
})
args.output.mkdir(parents=True, exist_ok=True)
fmt = FuncFormatter(lambda n, _: f'{n:,.0f}')
limit_ms = data['workload']['p95LimitMs']
limit_pct = data['workload']['minSuccessPercent']
protocol = f'k6 · 요청률마다 {data["workload"]["stageSeconds"]}초 × {data["workload"]["repetitions"]}회 · 기준 요청률 {focus:,}건/초'


def save(fig, filename):
    fig.savefig(args.output / f'{args.measurements.stem}-{filename}.png', dpi=160)
    plt.close(fig)


def make_figure(title, subtitle, rows=2, cols=2, legend='phases'):
    height = 1.4 + 2.75 * rows
    fig, axes = plt.subplots(rows, cols, figsize=(11, height), squeeze=False)
    fig.subplots_adjust(left=.106, right=.950, top=1-1.82/height, bottom=.6/height, wspace=.34, hspace=.71)
    fig.text(.055, 1-.36/height, title, color=ink, size=20, weight='bold', va='top')
    fig.text(.055, 1-.83/height, subtitle, color=muted, size=10, va='top')
    if legend == 'phases':
        handles = [Line2D([], [], color=c, marker=m, linestyle=ls, markerfacecolor='white',
                          label=label, linewidth=1.6)
                   for c, m, ls, label in zip(colors, ('o','s'), ('-','--'), labels)]
    elif legend == 'services':
        handles = [Line2D([], [], color=db_colors[k], marker=db_markers[k], label=db_names[k],
                          markersize=4, linewidth=1.6) for k in db_colors]
    else:
        handles = []
    if handles:
        fig.legend(handles=handles, loc='upper right', bbox_to_anchor=(.955,1-.80/height),
                   ncol=len(handles), frameon=False, labelcolor=ink, fontsize=9)
    return fig, axes


def style(ax, title, unit, cap=None, baseline_zero=True):
    ax.set_title(title, loc='left', fontsize=12, weight='bold', color=ink, pad=12)
    ax.set_ylabel(unit, color=muted, fontsize=9)
    ax.set_xlim(rates[0]-35, rates[-1]+40)
    ax.set_xticks(sorted({100, 300, 500, 750, 1000, focus}.intersection(rates)))
    ax.xaxis.set_major_formatter(fmt)
    ax.tick_params(length=0, labelsize=8.4, colors=muted, pad=5)
    ax.set_axisbelow(True)
    ax.grid(axis='y', color=grid, linewidth=.8)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.axvline(focus, color='#dbe6f8', linewidth=1, zorder=0)
    if baseline_zero:
        ax.set_ylim(bottom=0)
    if cap is not None:
        ax.axhline(cap, color=target, linewidth=1, linestyle=':', zorder=1)
        ax.annotate(f'{cap:g} 기준', (rates[-1],cap), xytext=(2,4), textcoords='offset points',
                    ha='right', color=target, fontsize=8, bbox={'fc':'white','ec':'none','pad':1.3})


def curves(ax, get):
    for rows, color, marker, line in zip((before,after), colors, ('o','s'), ('-','--')):
        ax.plot(rates, [get(row) for row in rows], color=color, marker=marker, linestyle=line,
                markerfacecolor='white', markersize=4.2, linewidth=1.75)


def footer(fig, note):
    fig.text(.055, .18/fig.get_figheight(), note, fontsize=8.6, color=muted, va='bottom')


def summary():
    peaks = [max((r['medianSuccessfulRps'] for r in rows if r['passed']), default=None) for rows in (before,after)]
    fig = plt.figure(figsize=(10, 5.15))
    fig.text(.055, .924, '로컬 C 재배치 전후의 k6 실측', fontsize=22, weight='bold', color=ink)
    fig.text(.055, .856, f'두 사용자 · 세 회차 모두 p95 {limit_ms} ms 이하와 성공률 {limit_pct}% 이상',
             fontsize=10.2, color=muted)
    if all(v is not None for v in peaks):
        delta = (peaks[1]/peaks[0]-1)*100
        fig.text(.949, .923, f'{delta:+.2f}%', ha='right', fontsize=25, weight='bold', color=accent)
        fig.text(.949, .864, '기준 충족 처리량의 변화', ha='right', fontsize=9, color=muted)
    ax = fig.add_axes([.23,.435,.70,.34])
    ymax = max(v or 0 for v in peaks)
    ax.set_xlim(0,max(160,ymax * 1.25))
    ax.set_ylim(-.52,1.52)
    ax.xaxis.set_major_formatter(fmt)
    ax.grid(axis='x', color=grid, linewidth=.8)
    ax.set_axisbelow(True)
    ax.set_yticks([])
    ax.tick_params(axis='x', length=0, pad=5, colors=muted, labelsize=8.7)
    for spine in ax.spines.values():
        spine.set_visible(False)
    for y,value,label,color in zip((1,0), peaks, labels, colors):
        if value is not None:
            ax.barh(y,value,height=.32,color=color)
        ax.annotate(label, (0,y),xytext=(-10,0),textcoords='offset points',ha='right',va='center',
                    weight='bold',color=ink,fontsize=10)
        ax.annotate(f'{value:,.2f}' if value is not None else '충족 단계 없음',
                    (value or 0,y),xytext=(8,0),textcoords='offset points',va='center',
                    color=color,fontsize=14,weight='bold')
    fig.text(.95,.354,'기준을 충족한 최고 성공 처리량 (건/초)',ha='right',color=muted,fontsize=9)
    fig.add_artist(Line2D([.055,.949],[.316,.316],color=grid,linewidth=1))
    fig.text(.055,.254,f'같은 {focus:,}건/초 부하에서',color=ink,fontsize=11.5,weight='bold')
    metrics = [
        ('사용자 1 p95', lambda r:r['worstUserP95Ms']['1'], 'ms'),
        ('앱 PC CPU', lambda r:r['host']['cpuPercent'], '%'),
        ('앱 PC 디스크 활동 시간', lambda r:r['host']['diskBusyPercent'], '%'),
        ('A 컨테이너 CPU', lambda r:r['services']['shard-a']['cpuPercent'], '%'),
    ]
    for x,(title,get,unit) in zip((.055,.284,.511,.75),metrics):
        fig.text(x,.183,title,color=muted,fontsize=8.9)
        a,b = [get(row) for row in focus_rows]
        fig.text(x,.114,f'{a:.2f} → {b:.2f} {unit}',color=ink,fontsize=12.0,weight='bold')
    footer(fig,'p95는 세 회차 중 최댓값. 자원 사용률은 세 회차 표본의 평균.')
    save(fig,'summary')


def latency():
    fig, axes = make_figure('응답 지연 · 평균, p50, p95', protocol, 3, 3)
    users = ('전체', '사용자 1 · 계속 A', '사용자 3 · A → C')
    for row,(user,title) in enumerate(zip(('overall','user1','user3'),users)):
        for col,(metric,name) in enumerate((('average','평균'),('p50','p50'),('p95','p95'))):
            ax = axes[row,col]
            curves(ax, lambda r:r['latencyMs'][user][metric])
            style(ax,f'{title} / {name}','ms',limit_ms if metric=='p95' else None)
            if metric=='p95':
                ax.set_ylim(top=max(limit_ms+8, ax.get_ylim()[1]))
    footer(fig,'HTTP 200 응답 지연의 회차별 통계 세 개를 중앙값으로 표시했다. 가로축은 목표 요청률(건/초)이다.')
    save(fig,'latency')


def requests():
    fig, axes = make_figure('요청 처리량과 성공률', protocol, 3, 2)
    ax = axes[0,0]
    curves(ax,lambda r:r['medianSuccessfulRps'])
    for rows,color in zip((before,after),colors):
        ax.plot(rates,[r['medianCompletedRps'] for r in rows],color=color,alpha=.45,
                linestyle=':',linewidth=1.35,zorder=0)
    style(ax,'초당 성공·완료 요청','건/초')
    ax.text(.02,.90,'점선은 완료 요청 전체',transform=ax.transAxes,color=muted,fontsize=8.4)
    ax = axes[0,1]
    curves(ax,lambda r:r['worstUserSuccessPercent'])
    style(ax,'가장 낮은 사용자 성공률','%',limit_pct,False)
    ax.set_ylim(min(r['worstUserSuccessPercent'] for r in before+after)-1, 100.7)
    ax = axes[1,0]
    curves(ax,lambda r:r['counts']['successful'])
    for rows,color in zip((before,after),colors):
        ax.plot(rates,[r['counts']['scheduled'] for r in rows],color=color,alpha=.55,
                linestyle=':',linewidth=1.35,zorder=0)
    style(ax,'예약 요청과 HTTP 200 응답','건 · 세 회차 합계')
    ax.text(.02,.90,'점선은 예약 요청 전체',transform=ax.transAxes,color=muted,fontsize=8.4)
    ax = axes[1,1]
    for rows,color,offset in zip((before,after),colors,(-12,12)):
        positions = [i+offset for i in rates]
        bottoms = [0]*len(rates)
        for key, alpha in [('dropped',1),('transportErrors',.65),('unavailable',.46),
                           ('otherHttpErrors',.31),('otherUncompleted',.2)]:
            values = [r['counts'][key] for r in rows]
            ax.bar(positions,values,24,bottom=bottoms,color=color,alpha=alpha,zorder=2)
            bottoms = [a+b for a,b in zip(bottoms,values)]
    style(ax,'미시작 요청 및 오류','건 · 세 회차 합계')
    errors = sum(sum(row['counts'][k] for k in ('transportErrors','unavailable','otherHttpErrors','otherUncompleted'))
                 for row in before+after)
    if not errors:
        ax.text(.02,.90,'HTTP 오류·전송 오류 0건',transform=ax.transAxes,color=muted,fontsize=8.4)
    ax = axes[2,0]
    for uid, alpha, mark in [('1',1,'o'),('3',.63,'x')]:
        for rows,color,ls in zip((before,after),colors,('-','--')):
            ax.plot(rates, [r['userSuccessPercent'][uid] for r in rows],color=color,alpha=alpha,linestyle=ls,
                    marker=mark,markerfacecolor='white',markersize=4,linewidth=1.65)
    style(ax,'사용자별 성공률','%',limit_pct,False)
    ax.set_ylim(min(v for r in before+after for v in r['userSuccessPercent'].values())-1, 100.7)
    ax.text(.022,.023,'원은 사용자 1 · ×는 사용자 3',transform=ax.transAxes,color=muted,fontsize=8.4)
    ax = axes[2,1]
    ax.set_title('단계별 기준 충족',loc='left',fontsize=12,weight='bold',color=ink,pad=12)
    ax.set_axis_off()
    for i,rate in enumerate(rates):
        ax.text(.295+i*.100,.76,f'{rate:,}',fontsize=8.5,ha='center',color=muted)
    for rows,label,y in ((before,'A·B',.52),(after,'+ 로컬 C',.27)):
        ax.text(.01,y,label,fontsize=9.5,color=ink,ha='left',va='center',weight='bold')
        for i,r in enumerate(rows):
            passed=r['passed']
            ax.text(.295+i*.100,y,'통과' if passed else '미달',color=accent if passed else '#855239',
                    fontsize=8.2,ha='center',va='center',
                    bbox={'boxstyle':'round,pad=.27','fc':'#eef4ff' if passed else '#f7efea','ec':'none'})
    footer(fig,'가로축은 목표 요청률(건/초). 성공률 분모에는 k6가 시작하지 못한 요청도 포함한다.')
    save(fig,'requests')


def host():
    fig, axes = make_figure('앱 PC 전체의 CPU와 디스크', protocol)
    specs = [('cpuPercent','전체 CPU 사용률','%'), ('diskBusyPercent','디스크 활동 시간','%'),
             ('diskReadMBps','디스크 읽기 속도','MB/s'), ('diskWriteMBps','디스크 쓰기 속도','MB/s')]
    for ax,(key,title,unit) in zip(axes.flat,specs):
        curves(ax,lambda r:r['host'][key])
        style(ax,title,unit)
        if key == 'cpuPercent':
            ax.set_ylim(0,100)
        elif key == 'diskBusyPercent':
            highest = max(r['host'][key] for r in before + after)
            ax.set_ylim(0, min(100, max(1, highest * 1.2)))
    footer(fig,'Windows 물리 디스크 전체 기준. 디스크 활동 시간은 I/O를 처리한 시간 비율이다. 가로축은 목표 요청률(건/초).')
    save(fig,'host')


def database():
    specs = [('cpuPercent', '컨테이너 CPU', '%'), ('blockReadMBps', '컨테이너 블록 읽기', 'MB/s'),
             ('blockWriteMBps', '컨테이너 블록 쓰기', 'MB/s'), ('pgHitsPerSecond', '공유 버퍼 적중', '블록/초'),
             ('pgReadsPerSecond', '공유 버퍼 미적중 읽기', '블록/초')]
    measured = []
    zero_only = []
    for key, title, unit in specs:
        maximum = max(r['services'][s][key] for r in before+after for s in r['services'])
        if maximum:
            measured.append((key, title, unit, maximum))
        else:
            zero_only.append(f'{title} 0 {unit}')
    fig, axes = make_figure('컨테이너 자원과 PostgreSQL 블록 접근', protocol, len(measured), 2, 'services')
    for index,(key,title,unit,maximum) in enumerate(measured):
        for col,phase in enumerate((before,after)):
            ax=axes[index,col]
            for service in phase[0]['services']:
                ax.plot(rates,[r['services'][service][key] for r in phase],color=db_colors[service],
                        marker=db_markers[service],markersize=3.1,linewidth=1.45,markerfacecolor='white')
            style(ax,f'{title} · {labels[col]}',unit)
            ax.set_ylim(0, maximum * 1.12)
    if zero_only:
        fig.subplots_adjust(bottom=1.15 / fig.get_figheight())
        fig.text(.055,.63/fig.get_figheight(),'전 단계 기록값 0  ·  ' + '  ·  '.join(zero_only),
                 color=ink,fontsize=9.4)
    footer(fig,'가로축은 목표 요청률(건/초). Docker 블록 I/O는 표시 정밀도의 영향을 받으며, 공유 버퍼 미적중은 물리 디스크 읽기와 구분된다.')
    save(fig,'database')


summary()
latency()
requests()
host()
database()
