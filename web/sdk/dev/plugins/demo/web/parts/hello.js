/** In a file of its own, because relative imports must work too. */
export function hello(element, host) {
  element.textContent = `version 1, ${host.data.current.detail.id}`;
  return () => {
    window.helloEnded = (window.helloEnded ?? 0) + 1;
  };
}
