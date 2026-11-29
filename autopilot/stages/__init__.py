from .analyse import EditPlan, Inspect, Transcribe
from .captions import Captions
from .clean import CleanTranscript
from .clips import ClipFinder
from .copywriter import CopyWriter
from .covers import Covers
from .render import RenderMaster, Vertical
from .review import ReviewClips, ReviewCopy
from .schedule import Calendar, Package, Report

STAGES = [Inspect, Transcribe, CleanTranscript, EditPlan, RenderMaster, Vertical, ClipFinder, ReviewClips, Captions, Covers,
          CopyWriter, ReviewCopy, Calendar, Package, Report]

# Stage numbers (for --from-stage) come from the order above: insert a stage and the numbers follow.
for _n, _cls in enumerate(STAGES, 1):
    _cls.number = _n
