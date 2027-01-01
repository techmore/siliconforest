// SPDX-License-Identifier: MIT
// Included in IOFramebuffer.cpp so we can read its existing private state.
// A failure report must not call back into a potentially wedged device.
IOReturn IOFramebuffer::diagnoseReport(void *p1, void *p2, void *p3, void *p4)
{
    if (!__private) return kIOReturnNotReady;
    IOLog("IOFramebuffer diagnostic: registry=%#llx online=%u width=%u height=%u rowBytes=%u depth=%u\n",
          (unsigned long long)__private->regID, (unsigned)__private->online,
          (unsigned)__private->pixelInfo.activeWidth, (unsigned)__private->pixelInfo.activeHeight,
          (unsigned)__private->pixelInfo.bytesPerRow, (unsigned)__private->pixelInfo.bitsPerPixel);
    // Vendor-specific requests require an override. Never write to opaque buffers.
    return (p1 || p2 || p3 || p4) ? kIOReturnUnsupported : kIOReturnSuccess;
}
