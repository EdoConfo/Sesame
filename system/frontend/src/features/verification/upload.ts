/**
 * Builds the multipart forms that carry recorded clips to the verification endpoints.
 */

/**
 * Puts a recorded clip into a multipart form, as the `audio` field.
 *
 * The generated client types binary fields as strings, so requests pass a placeholder body to
 * satisfy the types and this form, which holds the real Blob, through their `bodySerializer`.
 * The browser then sets the multipart content type and its boundary by itself.
 *
 * @param clip - The recorded clip.
 * @returns The form to send.
 */
export function clipForm(clip: Blob): FormData {
  const form = new FormData();
  form.append('audio', clip);
  return form;
}
