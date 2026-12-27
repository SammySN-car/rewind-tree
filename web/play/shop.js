/* What this page says about the free games beyond their list: the shelves they stand on. */

export const KINDS = {
  story: "Stories and adventures", action: "Action", puzzle: "Puzzles and planning",
  racing: "Racing", sport: "Sport", board: "Board and card games", music: "Music",
  more: "More games",
};
export const about = game => ({kind: "more", ...game});

/* The games of each kind that has any, in the order above, after those with a trained AI and
   those for two. */
export function shelves(games) {
  return [{kind: "ai", title: "AI teammates and opponents",
    games: games.filter(game => game.partner)},
    {kind: "together", title: "For two", games: games.filter(game => game.players > 1)},
    ...Object.entries(KINDS).map(([kind, title]) =>
      ({kind, title, games: games.filter(game => about(game).kind === kind)}))]
    .filter(shelf => shelf.games.length);
}
/* The games that somebody looks for: all words, in a title, an author or a description. */
export function search(games, words, system, two) {
  const wanted = words.toLowerCase().split(/\s+/).filter(Boolean);
  return games.filter(game => {
    if (system && game.system !== system || two && !(game.players > 1)) return false;
    const {credit = {}} = game;
    const text = [game.title, credit.author, credit.line, KINDS[about(game).kind], game.short]
      .join(" ").toLowerCase();
    return wanted.every(word => text.includes(word));
  });
}
