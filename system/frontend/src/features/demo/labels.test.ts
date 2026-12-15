import { describe, expect, it } from 'vitest';
import { enMessages } from '../../i18n/en.ts';
import { labelChoiceKey, labelChoices, trueLabelOf } from './labels.ts';

describe('label choices', () => {
  it('send the label the backend expects for each choice', () => {
    expect(labelChoices.map(trueLabelOf)).toEqual([
      'genuine',
      'impostor',
      'impostor',
      'replay',
      'clone',
    ]);
  });

  it('have a string in the dictionary for each choice', () => {
    for (const choice of labelChoices) {
      expect(enMessages[labelChoiceKey(choice)]).toBeTruthy();
    }
  });
});
