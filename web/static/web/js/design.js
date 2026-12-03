"use strict";

// Only show or hide server-rendered edges; labels are never inserted as HTML.
const designFilter = document.getElementById("design-filter");
if (designFilter) {
  const designLinks = document.querySelectorAll(".design-link");
  const updateDesignLinks = () => {
    const selected = designFilter.value;
    designLinks.forEach((link) => {
      link.toggleAttribute("hidden", !!selected && link.dataset.source !== selected && link.dataset.target !== selected);
    });
  };
  designFilter.addEventListener("change", updateDesignLinks);
  updateDesignLinks();
}
