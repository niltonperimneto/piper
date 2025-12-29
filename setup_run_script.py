import sys
import os

with open('piper.in', 'r') as f:
    content = f.read()

content = content.replace('@gtk_major_version@', '4')
content = content.replace('@gtk_minor_version@', '0')
content = content.replace('@devel@', "import sys, os; sys.path.insert(0, os.path.abspath('.'))")
content = content.replace('@pkgdatadir@', os.path.abspath('.'))
content = content.replace('@localedir@', '/usr/share/locale')
content = content.replace('@RATBAGD_API_VERSION@', '2')

with open('run_piper.py', 'w') as f:
    f.write(content)

os.chmod('run_piper.py', 0o755)
