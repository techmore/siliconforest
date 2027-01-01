/* SPDX-License-Identifier: MIT */
/* The selection calls of WindowServer/rpc.h; main.m plays the compositor. */
#include <stddef.h>
#include <stdint.h>
typedef void (*WSSelectionSendHandler)(const char *mimeType, int fd);
int _windowServerSetSelection(const char *const *mimeTypes, int count, WSSelectionSendHandler handler);
int _windowServerSelectionIsOurs(void);
unsigned _windowServerSelectionGeneration(void);
int _windowServerCopySelectionMimeTypes(char ***mimeTypesOut);
void *_windowServerReadSelection(const char *mimeType, size_t *lengthOut);
int _windowServerCopyDragMimeTypes(char ***mimeTypesOut, uint32_t *sourceActionsOut);
void *_windowServerReadDrag(const char *mimeType, size_t *lengthOut);
