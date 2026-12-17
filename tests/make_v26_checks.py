"""2.6, 2.7: makes v26_checks.txt - Tasks: the apps and processes on the PC, ending and minimising one"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pc'))
from navilink import main as n  # noqa: E402


class Out(object):
    def note(self, *a):
        pass
    event = state = note


def row(i):
    return '%d %d' % (150, 94 + 33 * i + 15)


tasks = n.Tasks(Out(), n.DemoApps(), clock=lambda: 1000.0)
first = tasks.lines(1000.0)['K']
tasks.message = 'Grand Theft Auto V ended'
tasks.backend.list = tasks.backend.list[1:]
after = tasks.lines(1003.0)['K']
tasks.message = ''
tasks.command(3, 1)
background = tasks.lines(1006.0)['K']
tasks.command(3, 3)
by_cpu = tasks.lines(1009.0)['K']
tasks.command(3, 0)
apps_again = tasks.lines(1012.0)['K']
many = n.DemoApps()
many.list = many.list + [dict(a, pid=a['pid'] + 1, name=a['name'] + ' 2', front=False, hung=False)
                         for a in many.list]
paged = n.Tasks(Out(), many, clock=lambda: 1000.0).lines(1000.0)['K']

lines = ['# 2.6, 2.7: Tasks (made by make_v26_checks.py)', '#connected 1', '#tick 100',
         '#view 12', '#tick 100', '#screen 12', '#shot chk/tasks_none.ppm', first, '#tick 100',
         '#shot chk/tasks_list.ppm',
         '# the stuck one chosen; a tap on End task is not enough, a hold is',
         '#down ' + row(0), '#up ' + row(0), '#tick 100', '#shot chk/tasks_chosen.ppm',
         '#down 380 236', '#up 380 236', '#tick 100', '#tx', '#shot chk/tasks_hold.ppm',
         '#down 380 236', '#tick 900', '#up 380 236', '#expect C ts 1 4120', '#tx',
         after, '#tick 100', '#shot chk/tasks_ended.ppm',
         '# Tarkov, which NaviLink may not end: minimised instead',
         '#down ' + row(0), '#up ' + row(0), '#tick 100', '#shot chk/tasks_admin.ppm',
         '#down 380 236', '#tick 900', '#up 380 236', '#tx',
         '# (nothing sent: NaviLink may not end it)',
         '#down 380 203', '#up 380 203', '#expect C ts 2 7712', '#tx',
         '# Background: asked of the PC; then by CPU: the miner on top, ended; Windows\' own not',
         '#down 120 73', '#up 120 73', '#expect C ts 3 1', '#tx', '#tick 100', '#shot chk/tasks_asking.ppm',
         background, '#tick 100', '#shot chk/tasks_background.ppm',
         '#down 274 73', '#up 274 73', '#expect C ts 3 3', '#tx', by_cpu, '#tick 100',
         '#down ' + row(0), '#up ' + row(0), '#tick 100', '#shot chk/tasks_miner.ppm',
         '#down 380 236', '#tick 900', '#up 380 236', '#expect C ts 1 9300', '#tx',
         '#down ' + row(1), '#up ' + row(1), '#tick 100', '#shot chk/tasks_windows.ppm',
         '#down 380 236', '#tick 900', '#up 380 236', '#tx',
         '# (nothing sent: part of Windows)',
         '# the PC started again (it sends the apps): told again what the chips say',
         '#tick 2100', apps_again, '#expect C ts 3 3', '#tx',
         '#down 50 73', '#up 50 73', '#down 214 73', '#up 214 73', '#tx',
         '# more apps than a page', paged, '#tick 100', '#down 444 73', '#up 444 73', '#tick 100',
         '#shot chk/tasks_page2.ppm',
         '# the menu: Tasks on its second page; the menu\'s settings: twelve tiles',
         '#menu', '#tick 100', '#menupage 1', '#shot chk/menu_tasks.ppm', '#down 416 60', '#up 416 60', '#tick 100',
         '#viewis 12',
         '#view 21', '#tick 100', '#shot chk/setup12.ppm']
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'v26_checks.txt'), 'w').write('\n'.join(lines) + '\n')
