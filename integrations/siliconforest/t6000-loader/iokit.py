"""Observe normal demand paging during J314s lab extension registration."""
from run import packet, require


def trace_iokit(stream, trace, slide, memory, inspect, reach, exception_registers, mode):
    vector = slide + 0xfffffe00075a4000
    reach('idle_thread_created', 0xfffffe00073ec284)
    reach('scheduler_started', 0xfffffe00073ec2c0)
    reach('thread_daemons', 0xfffffe00073ec2fc)
    reach('platform_iokit', 0xfffffe0007bb7c0c)
    reach('record_startup_extensions', 0xfffffe0007bf4134)
    # The inherited breakpoint stops before the first EL1 vector instruction.
    # The destination of this copy is pageable. Let the guest fault it in.
    fault = reach('pageable_copy_exception', 0xfffffe00075a4000)
    regs = exception_registers(stream)
    copy = 0xfffffe0007bf26d8
    require(regs['ESR_EL1'] == 0x96000047 and regs['FAR_EL1'] == fault[0] and
            regs['ELR_EL1'] == slide + copy and fault[30] == slide + 0xfffffe0007a9b5b0,
            'Unexpected exception in OSKext segment copy')
    require(packet(stream, f'z0,{vector:x},4') == 'OK', 'Cannot disarm EL1 breakpoint')
    retry = reach('pageable_copy_retry', copy)
    require(retry[0] == fault[0], 'Expected faulting store retry')
    reach('pageable_copy_return', 0xfffffe0007a9b5b0)
    if mode in ('platform', 'md0', 'launchd', 'amfi'):
        reach('register_crypto_functions', 0xfffffe0007ad4940)
    reach('platform_iokit_return', 0xfffffe00073ec4a0)
    if mode in ('platform', 'md0', 'launchd', 'amfi'):
        reach('kmem_context_ready', 0xfffffe0007ad61e0)
        reach('interrupts_enabled_return', 0xfffffe00073ec4b4)
        reach('initialize_screen_return', 0xfffffe00073ec4c0)
        reach('trust_cache_return', 0xfffffe00073ec5c0)
        reach('bsd_init', 0xfffffe00078ca108)
        if mode in ('md0', 'launchd', 'amfi'):
            reach('vfsinit_return', 0xfffffe00078ca594)
            reach('iokit_bsd_return', 0xfffffe00078ca64c)
            reach('find_root', 0xfffffe0007b8dee8)
            dev = reach('mdevadd', 0xfffffe000760e3fc)
            require(dev[3] == 0 and dev[2] > 0, 'Expected a virtual memory disk')
            disk = reach('mdevadd_return', 0xfffffe0007b8e1fc)
            device = disk[0] & 0xffffffff
            require(device != 0 and device & 0xffffff == 0, 'Expected md0 device')
            lookup = reach('md0_lookup', 0xfffffe0007b8e76c)
            require(lookup[0] & 0xffffffff == device, 'md0 lookup failed')
            if mode in ('launchd', 'amfi'):
                from ram_root import verify_launch
                result = verify_launch(trace, reach, inspect, memory, device, dev[2] << 12)
                if mode == 'amfi':
                    from ram_root import verify_missing_amfi
                    verify_missing_amfi(result, reach, memory, slide, lambda: exception_registers(stream))
                return result
            return dict(trace, stop='MD0_REGISTERED', root_bytes=dev[2] << 12,
                        total_active_pairs=(inspect()[0] - 33) // 2)
        reads = inspect()[0] - 33
        require(0 < reads <= 1024 and reads % 2 == 0, 'Incomplete active counter read')
        return dict(trace, stop='BSD_INIT', total_active_pairs=reads // 2)
    require(packet(stream, f'Z0,{vector:x},4') == 'OK', 'Cannot rearm EL1 breakpoint')
    reach('kmem_context_size', 0xfffffe0007ad61cc)
    require(memory(slide + 0xfffffe0007ad61d8, 4) == bytes.fromhex('00a940f9'), 'Unexpected context load')
    trap = reach('kmem_exception', 0xfffffe00075a4000)
    regs = exception_registers(stream)
    require(regs['ESR_EL1'] == 0x96000005 and regs['FAR_EL1'] == 0x150 and
            regs['ELR_EL1'] == slide + 0xfffffe0007ad61d8 and trap[8] == 0,
            'Unexpected exception after PE_init_iokit')
    reads = inspect()[0] - 33
    require(0 < reads <= 64 and reads % 2 == 0, 'Incomplete PMC pair')
    return dict(trace, stop='KMEM_CONTEXT_FAULT', total_active_pairs=reads // 2,
                syndrome=hex(regs['ESR_EL1']), elr=hex(regs['ELR_EL1']), far=hex(regs['FAR_EL1']))
