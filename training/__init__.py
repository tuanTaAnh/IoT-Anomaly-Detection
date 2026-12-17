"""Training code uses the same windowing module as the live processor."""

import sys

from training.config import PROCESSOR_SRC

sys.path.insert(0, str(PROCESSOR_SRC))
