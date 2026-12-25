/* Say so when a part of the page is missing or this browser is too old for it. */
import("./front.js").catch(error => {
  console.error(error);
  document.getElementById("front-says").classList.remove("waiting");
  document.getElementById("front-says").textContent = "A part of this page could not be "
    + "loaded. Please reload it. If that does not help, try a newer browser.";
});
