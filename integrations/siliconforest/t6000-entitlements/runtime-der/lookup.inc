// SPDX-License-Identifier: MIT
// Include after csblob_get_der_entitlements in bsd/kern/ubc_subr.c.
#include "lookup.h"

static bool
sf_der_take(struct sf_der_bytes *src, uint8_t tag, struct sf_der_bytes *value)
{
    if (src->length < 2 || src->data[0] != tag) return false;
    size_t n = src->data[1], header = 2;
    if (n >= 128) {
        size_t count = n - 128;
        if (!count || count > 2 || src->length < header + count || !src->data[2])
            return false;
        n = 0;
        while (count--) n = n * 256 + src->data[header++];
        if (n < 128) return false;
    }
    if (n > src->length - header) return false;
    *value = (struct sf_der_bytes){src->data + header, n};
    src->data += header + n;
    src->length -= header + n;
    return true;
}

static bool
sf_der_printable(struct sf_der_bytes s)
{
    for (size_t i = 0; i < s.length; i++)
        if (s.data[i] < 32 || s.data[i] > 126) return false;
    return true;
}

static int
sf_der_compare(struct sf_der_bytes a, struct sf_der_bytes b)
{
    for (size_t i = 0; i < a.length && i < b.length; i++)
        if (a.data[i] != b.data[i]) return (int)a.data[i] - b.data[i];
    return (a.length > b.length) - (a.length < b.length);
}

static enum sf_der_result
sf_der_dictionary(struct sf_der_bytes input, struct sf_der_bytes key,
    struct sf_der_bytes *string)
{
    struct sf_der_bytes root, version, dict, previous = {0}, selected = {0};
    if (!sf_der_take(&input, 0x70, &root) || input.length ||
        !sf_der_take(&root, 0x02, &version) || version.length != 1 || version.data[0] != 1 ||
        !sf_der_take(&root, 0xb0, &dict) || root.length) return SF_DER_INVALID;

    enum sf_der_result result = SF_DER_MISSING;
    while (dict.length) {
        struct sf_der_bytes pair, name, value;
        if (!sf_der_take(&dict, 0x30, &pair) ||
            !sf_der_take(&pair, 0x0c, &name) || !name.length || name.length > 255 ||
            !sf_der_printable(name) || sf_der_compare(previous, name) >= 0 ||
            !pair.length) return SF_DER_INVALID;
        previous = name;
        uint8_t tag = pair.data[0];
        if (!sf_der_take(&pair, tag, &value) || pair.length) return SF_DER_INVALID;
        enum sf_der_result kind;
        if (tag == 1 && value.length == 1 && (value.data[0] == 0 || value.data[0] == 255))
            kind = value.data[0] ? SF_DER_TRUE : SF_DER_FALSE;
        else if (tag == 0x0c && sf_der_printable(value))
            kind = SF_DER_STRING;
        else return SF_DER_INVALID;
        if (!sf_der_compare(name, key)) {
            result = kind;
            if (kind == SF_DER_STRING) selected = value;
        }
    }
    // Publish only after validating every pair, including those after a match.
    *string = selected;
    return result;
}

enum sf_der_result
sf_der_lookup(struct cs_blob *blob, struct sf_der_bytes key, struct sf_der_bytes *string)
{
    if (!string) return SF_DER_INVALID;
    *string = (struct sf_der_bytes){0};
    const CS_GenericBlob *der = NULL;
    size_t length = 0;
    if (!blob || !blob->csb_cd || !key.data || !key.length || key.length > 255 ||
        !sf_der_printable(key) || !(blob->csb_flags & CS_VALID) ||
        blob->csb_cd->hashType != CS_HASHTYPE_SHA256 ||
        !blob->csb_hashtype || blob->csb_hashtype->cs_size != 32 ||
        blob->csb_hashtype->cs_digest_size != 32 ||
        csblob_get_der_entitlements(blob, &der, &length) ||
        !der || length < 8 || length > 65535 ||
        ntohl(der->magic) != CSMAGIC_EMBEDDED_DER_ENTITLEMENTS ||
        ntohl(der->length) != length) return SF_DER_INVALID;
    struct sf_der_bytes payload = {(const uint8_t *)der + 8, length - 8};
    return sf_der_dictionary(payload, key, string);
}
