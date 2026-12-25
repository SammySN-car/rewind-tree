/* Say so when a part of the page is missing, instead of showing an empty one. */
import("./app.js").catch(error => {
  console.error(error);
  document.getElementById("library-says").textContent =
    "A part of this page could not be loaded. Please reload it.";
});
