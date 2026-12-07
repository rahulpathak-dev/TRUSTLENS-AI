import { describe, expect, it } from 'vitest';
import { uploadOptionsSchema, validateImageFile } from './upload-validation';

describe('image upload validation', () => {
  it('accepts supported, non-empty images within the size limit', () => {
    expect(validateImageFile({ type: 'image/webp', size: 1024 }, 12)).toBeNull();
  });

  it('rejects unsupported MIME types and oversized uploads', () => {
    expect(validateImageFile({ type: 'image/svg+xml', size: 512 }, 12)).toMatch(/JPEG, PNG, or WebP/);
    expect(validateImageFile({ type: 'image/jpeg', size: 13 * 1024 * 1024 }, 12)).toMatch(/12 MB limit/);
  });

  it('requires consent and rejects reversed date filters', () => {
    expect(uploadOptionsSchema.safeParse({ consent: false, threshold: 0.2 }).success).toBe(false);
    const reversed = uploadOptionsSchema.safeParse({ consent: true, threshold: 0.2, date_from: '2026-04-10', date_to: '2026-04-09' });
    expect(reversed.success).toBe(false);
  });
});
