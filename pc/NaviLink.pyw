"""NaviLink: double-click to start (no console window). See README.txt.

The program is in the folder "navilink" next to this file. The installer
also starts this file for its own steps (--stop, --bring-settings,
--restore-navigon, --after-install: see navilink/setupwizard.py).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# 2.5: started by NaviLink.exe (the Python inside it): the packages of env\ even if that Python did not
# take env\ as its environment by itself
if os.environ.get('__PYVENV_LAUNCHER__') and sys.prefix == sys.base_prefix:
    _site = os.path.join(HERE, 'env', 'Lib', 'site-packages')
    if os.path.isdir(_site):
        import site
        site.addsitedir(_site)
SETUP_STEPS = ('--stop', '--bring-settings', '--restore-navigon', '--after-install')
try:
    if len(sys.argv) > 1 and sys.argv[1] in SETUP_STEPS:
        from navilink import setupwizard
        sys.exit(setupwizard.main())
    from navilink import app
    sys.exit(app.main())
except SystemExit:
    raise
except BaseException:
    # pythonw has no window to show an error in: it goes into a file
    import traceback
    with open(os.path.join(HERE, 'navilink_error.txt'), 'w', encoding='utf-8') as f:
        traceback.print_exc(file=f)
    raise
