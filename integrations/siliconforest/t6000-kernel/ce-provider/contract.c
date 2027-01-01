// Syntax only. These expressions are never linked or executed.
#include <stdbool.h>
#include <stddef.h>
#include <CoreEntitlements/V2/API.h>
#include <CoreEntitlements/V2/Kernel.h>

_Static_assert(sizeof(CEContext_t) > 0, "pmap_cs.h embeds CEContext_t");
_Static_assert(sizeof(CEKernelAPI_t) > 0, "AMFI requires a complete dispatch table");

void check_contract(const CEKernelAPI_t *api, const CEContext_t *source, void *runtime)
{
    CEContext_t context = {0};
    CEElement_t value = {0};
    CEBuffer_t buffer = {0};
    CEReturn_t result = kCEReturnError;
    const void *legacy = NULL;
    size_t length = 0;
    result = api->contextValueForKey(source, "Entitlements", &value);
    if (api->elementMatchBool(&value, true) == kCEReturnSuccess)
        api->elementGetCEBuffer(&value, &buffer);
    // Only check argument shape here. The PPL runtime is a separate dependency.
    result = api->contextInitWithTypeLegacy(runtime, kCEContextTypeProvisioningProfile,
        &context, buffer.data, buffer.length);
    result = api->contextInitWithTypeLegacy(runtime, kCEContextTypeProvisioningProfileEntitlements,
        &context, buffer.data, buffer.length);
    result = api->contextEvaluateAcceleration(&context, &length);
    if (result != kCEReturnV1NotEligibleForAcceleration)
        result = api->contextAccelerate(&context);
    if (api->contextCheckAcceleration(&context) == kCEReturnSuccess)
        api->contextGetLegacyContext(source, &legacy);
}
