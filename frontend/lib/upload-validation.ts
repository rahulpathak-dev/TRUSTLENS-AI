import { z } from 'zod';

const ACCEPTED_IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

export function validateImageFile(file: Pick<File, 'type' | 'size'>, maxMegabytes: number): string | null {
  if (!ACCEPTED_IMAGE_TYPES.has(file.type)) return 'Choose a JPEG, PNG, or WebP image.';
  if (file.size <= 0) return 'The selected image is empty.';
  if (file.size > maxMegabytes * 1024 * 1024) return `Image exceeds the ${maxMegabytes} MB limit.`;
  return null;
}

export const uploadOptionsSchema = z.object({
  consent: z.literal(true, { errorMap: () => ({ message: 'Confirm that you have permission to submit this image.' }) }),
  threshold: z.coerce.number().min(-1).max(1),
  date_from: z.string().optional(),
  date_to: z.string().optional(),
}).refine((value) => !value.date_from || !value.date_to || value.date_from <= value.date_to, {
  message: 'Start date must be before or equal to end date.',
  path: ['date_to'],
});
