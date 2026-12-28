/** Hands a file that was made in the page to the browser. */
export function save(content: Blob, name: string): void {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(content);
  link.download = name;
  link.click();
  // The download reads the address only after this function has ended.
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
