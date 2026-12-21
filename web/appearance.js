// Runs before the page paints, so a saved mat never flashes the default one.
(() => {
  const root = document.documentElement;
  const contrast = matchMedia("(prefers-contrast: more)");
  const read = name => {
    try { return localStorage.getItem(`arachne:${name}`) ?? ""; } catch { return ""; }
  };
  const apply = () => {
    root.dataset.mat = ["black", "blue", "cream"].includes(read("mat")) ? read("mat") : "green";
    root.dataset.text = read("text");
    root.classList.toggle("reduce", contrast.matches || read("reduce") === "on");
  };
  contrast.addEventListener("change", apply);
  addEventListener("storage", apply);
  addEventListener("arachne:appearance", apply);
  apply();
})();
