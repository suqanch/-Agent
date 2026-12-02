(() => {
  "use strict";
  const nav = document.querySelector("[data-report-nav]");
  const sections = [...document.querySelectorAll(".v3-report-main h2")];
  if (nav && sections.length) {
    sections.forEach((heading, index) => {
      if (!heading.id) heading.id = `section-${index + 1}`;
      const link = document.createElement("a");
      link.href = `#${heading.id}`;
      link.textContent = heading.textContent.replace(/^\s*#+\s*/, "");
      nav.appendChild(link);
    });
    const links = [...nav.querySelectorAll("a")];
    const observer = new IntersectionObserver((entries) => {
      entries.filter((entry) => entry.isIntersecting).forEach((entry) => {
        links.forEach((link) => link.classList.toggle("is-active", link.hash === `#${entry.target.id}`));
      });
    }, { rootMargin: "-20% 0px -70%", threshold: 0 });
    sections.forEach((section) => observer.observe(section));
  }

  const reveal = [...document.querySelectorAll(".v3-chart-card, .v3-report-main blockquote")];
  reveal.forEach((node) => node.classList.add("v3-reveal"));
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver((entries) => entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add("is-visible");
        observer.unobserve(entry.target);
      }
    }), { threshold: 0.08 });
    reveal.forEach((node) => observer.observe(node));
  } else {
    reveal.forEach((node) => node.classList.add("is-visible"));
  }
})();
