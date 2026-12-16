// Copyright (C) 2026 hidefbi
import { $ } from "./core.js";

export function showMenu(x, y, group) {
  const menu = $("#ctx-menu");
  menu.querySelectorAll("[data-group]").forEach((g) => { g.hidden = g.dataset.group !== group; });
  menu.hidden = false;
  const w = menu.offsetWidth;
  const h = menu.offsetHeight;
  menu.style.left = `${Math.min(x, window.innerWidth - w - 6)}px`;
  menu.style.top = `${Math.min(y, window.innerHeight - h - 6)}px`;
}

export function hideMenu() {
  $("#ctx-menu").hidden = true;
}

export function bindMenu() {
  const menu = $("#ctx-menu");
  menu.addEventListener("mousedown", (e) => e.preventDefault());
  menu.addEventListener("click", (e) => {
    if (e.target.closest("button")) hideMenu();
  });
  document.addEventListener("pointerdown", (e) => {
    if (!menu.contains(e.target)) hideMenu();
  });
  window.addEventListener("scroll", hideMenu, true);
}
