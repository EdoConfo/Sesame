/**
 * Builds the multipart forms that carry recorded clips to the enrollment endpoints.
 */

/**
 * Puts a recorded clip, and the other form fields, into a multipart form.
 *
 * The generated client types binary fields as strings, so requests pass a placeholder body to
 * satisfy the types and this form, which holds the real Blob, through their `bodySerializer`.
 * The browser then sets the multipart content type and its boundary by itself.
 *
 * @param clip - The recorded clip, sent as the `audio` field.
 * @param fields - Other form fields, sent as text.
 * @returns The form to send.
 */
export function clipForm(
  clip: Blob,
  fields: Readonly<Record<string, string | boolean>> = {},
): FormData {
  const form = new FormData();
  form.append('audio', clip);
  for (const [name, value] of Object.entries(fields)) {
    form.append(name, String(value));
  }
  return form;
}
