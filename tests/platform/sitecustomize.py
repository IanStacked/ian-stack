"""Python loads this first on the made-up computer, so install believes it is on the system the test is about."""

import os
import sys

sys.platform = os.environ["PLATFORM"]
