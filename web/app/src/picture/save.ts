/** Hands a file that was made in the page to the browser. */
export function save(content: Blob, name: string): void {
  const address = URL.createObjectURL(content);
  saveFrom(address, name);
  // The download reads the address only after this function has ended.
  setTimeout(() => URL.revokeObjectURL(address), 60_000);
}

/** Lets the browser save what is at an address of the server, which also gives it a name. */
export function saveFrom(address: string, name = ''): void {
  const link = document.createElement('a');
  link.href = address;
  link.download = name;
  link.click();
}
