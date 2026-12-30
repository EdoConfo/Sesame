import { describe, expect, it } from 'vitest';
import { isTestModel, modelName } from './models.ts';

describe('modelName', () => {
  it('writes the known models as they are published', () => {
    expect(modelName('ecapa-tdnn-voxceleb')).toBe('ECAPA-TDNN (VoxCeleb)');
    expect(modelName('faster-whisper-large-v3')).toBe('Whisper large-v3 (faster-whisper)');
    expect(modelName('mlx-whisper-small')).toBe('Whisper small (mlx-whisper)');
  });

  it('leaves an unknown model as the backend calls it', () => {
    expect(modelName('new-model')).toBe('new-model');
  });
});

describe('isTestModel', () => {
  it('tells the stand-ins from the real models', () => {
    expect(isTestModel('fake-lookup')).toBe(true);
    expect(isTestModel('egemaps-v02')).toBe(false);
  });
});
