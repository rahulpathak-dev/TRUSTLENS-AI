import { describe, expect, it } from 'vitest';
import { getApiErrorMessage } from './api-error';

describe('API error messages', () => {
  it('formats structured validation errors for users', () => {
    expect(getApiErrorMessage([{ msg: 'Email is invalid' }], 'Could not sign in')).toBe('Email is invalid');
  });

  it('uses the fallback when the response has no readable detail', () => {
    expect(getApiErrorMessage({ code: 'unknown' }, 'Could not sign in')).toBe('Could not sign in');
  });
});
