"use strict";

// Reuse the article so opening a long announcement doesn't reload its images.
const expandNews = document.getElementById("expand-news");
if (expandNews) {
  const article = document.querySelector(".home-news-item");
  const reader = document.getElementById("news-reader");
  let position = 0;
  expandNews.hidden = false;
  expandNews.addEventListener("click", () => {
    position = article.scrollTop;
    reader.append(article);
    reader.showModal();
    article.scrollTop = position;
  });
  // Closed dialogs have no layout, so save the offset while the article is visible.
  article.addEventListener("scroll", () => {
    if (reader.open) position = article.scrollTop;
  });
  reader.addEventListener("close", () => {
    reader.before(article);
    article.scrollTop = position;
  });
}
