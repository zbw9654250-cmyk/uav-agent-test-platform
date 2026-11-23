"""Use the frozen G0 lifecycle; align the new test start to a declared AP epoch."""
from run_g0 import *
from run_g0 import Recorder as OriginalRecorder

class Recorder(OriginalRecorder):
    def hold(self, seconds):
        if self.phase=='warmup' and self.rc2==1500:
            epoch=self.scenario['test_epoch_ap_s']
            if self.t>epoch-2:
                raise RuntimeError('Readiness too late for frozen test epoch; preserve failed attempt')
            self.until(lambda:self.t>=epoch, max(15,(epoch-self.t)*3))
            if self.t>epoch+.15:
                raise RuntimeError('Missed frozen test epoch')
        else:
            super().hold(seconds)
