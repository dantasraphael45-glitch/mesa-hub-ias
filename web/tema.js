"use strict";

/* Aplica o tema antes do primeiro desenho, para a tela não piscar. O resto do tema fica em mesa-ui.js. */
(() => {
  let tema = "auto";
  try {
    tema = localStorage.getItem("mesa.tema") || "auto";
  } catch (error) {
    /* armazenamento bloqueado: segue o Windows */
  }
  if (tema !== "light" && tema !== "dark") tema = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.dataset.theme = tema;
})();
