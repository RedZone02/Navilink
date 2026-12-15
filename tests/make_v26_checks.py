"""2.6: makes v26_checks.txt - Tasks: the apps on the PC, ending and minimising one"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pc'))
from navilink import main as n  # noqa: E402


class Out(object):
    def note(self, *a):
        pass
    event = state = note


tasks = n.Tasks(Out(), n.DemoApps(), clock=lambda: 1000.0)
first = tasks.lines(1000.0)['K']
tasks.message = 'Grand Theft Auto V ended'
tasks.backend.list = tasks.backend.list[1:]
after = tasks.lines(1003.0)['K']
many = n.DemoApps()
many.list = many.list + [dict(a, pid=a['pid'] + 1, name=a['name'] + ' 2', front=False, hung=False)
                         for a in many.list]
paged = n.Tasks(Out(), many, clock=lambda: 1000.0).lines(1000.0)['K']

lines = ['# 2.6: Tasks (made by make_v26_checks.py)', '#connected 1', '#tick 100',
         '#view 12', '#tick 100', '#screen 12', '#shot chk/tasks_none.ppm', first, '#tick 100',
         '#shot chk/tasks_list.ppm',
         '# the stuck one chosen; a tap on End task is not enough, a hold is',
         '#down 150 76', '#up 150 76', '#tick 100', '#shot chk/tasks_chosen.ppm',
         '#down 380 230', '#up 380 230', '#tick 100', '#tx', '#shot chk/tasks_hold.ppm',
         '#down 380 230', '#tick 900', '#up 380 230', '#expect C ts 1 4120', '#tx',
         after, '#tick 100', '#shot chk/tasks_ended.ppm',
         '# Tarkov, which NaviLink may not end: minimised instead',
         '#down 150 110', '#up 150 110', '#tick 100', '#shot chk/tasks_admin.ppm',
         '#down 380 230', '#tick 900', '#up 380 230', '#tx',
         '# (nothing sent: NaviLink may not end it)',
         '#down 380 188', '#up 380 188', '#expect C ts 2 7712', '#tx',
         '# more apps than a page', paged, '#tick 100', '#down 399 40', '#up 399 40', '#tick 100',
         '#shot chk/tasks_page2.ppm',
         '# the menu: Tasks on its second page; the menu\'s settings: twelve tiles',
         '#menu', '#tick 100', '#menupage 1', '#shot chk/menu_tasks.ppm', '#down 416 60', '#up 416 60', '#tick 100',
         '#viewis 12',
         '#view 21', '#tick 100', '#shot chk/setup12.ppm']
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'v26_checks.txt'), 'w').write('\n'.join(lines) + '\n')
