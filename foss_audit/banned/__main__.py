"""`python -m foss_audit.banned ...`"""

import sys

from foss_audit.banned.cli import main

sys.exit(main(sys.argv[1:]))
