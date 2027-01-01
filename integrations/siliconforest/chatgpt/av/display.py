"""Restrict the retained Firefox display implementation to unprotected samples."""
import sys
from pathlib import Path

source = Path(sys.argv[1])
text = source.read_text()
setter = "- (void)setPreventsCapture:(BOOL)prevents { _preventsCapture = prevents; }"
enqueue = "    CVImageBufferRef pixels = CMSampleBufferGetImageBuffer(sampleBuffer);"
if text.count(setter) != 1 or text.count(enqueue) != 1:
    raise ValueError("unknown display implementation")
text = text.replace(setter, """- (id)sampleBufferRenderer { return self; }
- (void)setPreventsCapture:(BOOL)prevents {
    _preventsCapture = prevents;
    if (prevents) {
        [self setContents:nil];
        _status = AVQueuedSampleBufferRenderingStatusFailed;
        [_error release];
        _error = [avError(AVErrorDecoderNotFound, @"Protected display is unavailable.") retain];
    }
}""").replace(enqueue, "    if (_preventsCapture) return;\n" + enqueue)
source.write_text(text.replace("- (BOOL)isReadyForMoreMediaData { return YES; }",
                               "- (BOOL)isReadyForMoreMediaData { return !_preventsCapture; }"))
