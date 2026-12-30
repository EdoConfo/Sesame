/**
 * Readable names of the models that the backend tells by their identifiers.
 */

/** Published names of the models, the same in every language, with their training data. */
const publishedNames: Readonly<Record<string, string>> = {
  'ecapa-tdnn-voxceleb': 'ECAPA-TDNN (VoxCeleb)',
  'gmm-ubm-mfcc': 'GMM-UBM (MFCC)',
  'aasist-asvspoof2019-la': 'AASIST (ASVspoof 2019 LA)',
  'egemaps-v02': 'eGeMAPS v02',
};

/** Whisper comes with the engine that runs it and its size, e.g. `faster-whisper-large-v3`. */
const whisper = /^(faster|mlx)-whisper-(.+)$/;

/**
 * Returns the name of a model as it is usually written.
 *
 * @param id - Identifier returned by the backend.
 * @returns The readable name, or the identifier itself if the model is not known here.
 */
export function modelName(id: string): string {
  const [, engine, size] = whisper.exec(id) ?? [];
  if (engine !== undefined && size !== undefined) {
    return `Whisper ${size} (${engine}-whisper)`;
  }
  return publishedNames[id] ?? id;
}

/**
 * Tells whether a model is one of the stand-ins that the backend uses without the real models.
 *
 * @param id - Identifier returned by the backend.
 */
export function isTestModel(id: string): boolean {
  return id.startsWith('fake-');
}
