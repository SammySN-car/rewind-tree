/* What the player is made of, for the two pages that show it. `view.js` brings it to life. */

export const ICONS = `<svg hidden aria-hidden="true">
  <symbol id="i-back" viewBox="0 0 16 16"><path d="M8 3.2v9.6a.7.7 0 0 1-1.1.6L.7 8.6a.7.7 0 0 1 0-1.2l6.2-4.8A.7.7 0 0 1 8 3.2zm7.5 0v9.6a.7.7 0 0 1-1.1.6L8.2 8.6a.7.7 0 0 1 0-1.2l6.2-4.8a.7.7 0 0 1 1.1.6z"/></symbol>
  <symbol id="i-play" viewBox="0 0 16 16"><path d="M3.5 2.7v10.6c0 .8.9 1.2 1.5.8l8.2-5.3a1 1 0 0 0 0-1.6L5 1.9c-.6-.4-1.5 0-1.5.8z"/></symbol>
  <symbol id="i-pause" viewBox="0 0 16 16"><rect x="3" y="2" width="3.6" height="12" rx="1.2"/><rect x="9.4" y="2" width="3.6" height="12" rx="1.2"/></symbol>
  <symbol id="i-arrow" viewBox="0 0 16 16"><path d="M7.3 3.6a.9.9 0 0 1 1.4 0l5 7a.9.9 0 0 1-.7 1.4H3a.9.9 0 0 1-.7-1.4z"/></symbol>
  <symbol id="i-left" viewBox="0 0 16 16"><path d="M10.5 2.5 5 8l5.5 5.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></symbol>
  <symbol id="i-pin" viewBox="0 0 16 16"><path d="M4.5 1.5h7A1.5 1.5 0 0 1 13 3v10.7a.8.8 0 0 1-1.2.7L8 12l-3.8 2.4a.8.8 0 0 1-1.2-.7V3a1.5 1.5 0 0 1 1.5-1.5z"/></symbol>
  <symbol id="i-sound" viewBox="0 0 16 16"><path d="M8 2.8v10.4c0 .6-.7.9-1.2.5L3.7 11H2a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h1.7l3.1-2.7c.5-.4 1.2-.1 1.2.5z"/><path d="M10.5 5.3a3.8 3.8 0 0 1 0 5.4M12.7 3.2a6.8 6.8 0 0 1 0 9.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></symbol>
  <symbol id="i-mute" viewBox="0 0 16 16"><path d="M8 2.8v10.4c0 .6-.7.9-1.2.5L3.7 11H2a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h1.7l3.1-2.7c.5-.4 1.2-.1 1.2.5z"/><path d="m10.8 6 4 4m0-4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></symbol>
  <symbol id="i-full" viewBox="0 0 16 16"><path d="M2.5 6V3.5a1 1 0 0 1 1-1H6m4 0h2.5a1 1 0 0 1 1 1V6m0 4v2.5a1 1 0 0 1-1 1H10m-4 0H3.5a1 1 0 0 1-1-1V10" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></symbol>
  <symbol id="i-again" viewBox="0 0 16 16"><path d="M8 1.7v5.8M4.7 3.8a5.6 5.6 0 1 0 6.6 0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></symbol>
  <symbol id="i-set" viewBox="0 0 16 16"><path d="M2 4.5h6m5 0h1M2 11.5h1m5 0h6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><circle cx="10.5" cy="4.5" r="2" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="5.5" cy="11.5" r="2" fill="none" stroke="currentColor" stroke-width="1.8"/></symbol>
  <symbol id="i-two" viewBox="0 0 16 16"><circle cx="5.2" cy="5" r="2.7"/><path d="M.6 13.2c0-2.6 2-4.3 4.6-4.3s4.6 1.7 4.6 4.3c0 .5-.3.8-.8.8H1.4c-.5 0-.8-.3-.8-.8z"/><path d="M10 2.6a2.5 2.5 0 1 1 .6 4.8M11.5 9.2c2.2.2 3.7 1.7 3.7 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></symbol>
</svg>`;

export const PLAY = `  <canvas class="wake" id="wake" aria-hidden="true"></canvas>
  <header class="top">
    <a class="button bare" id="leave" href="#"><svg class="i" aria-hidden="true"><use
      href="#i-left"/></svg><span>Games</span></a>
    <h1 id="title"></h1>
    <div class="tools">
      <label class="screens-of" id="screens-of" hidden><span class="quiet">Screens</span>
        <select class="field-of" data-setting="layout">
          <option value="auto">Screens: best fit</option>
          <option value="stacked">One above the other</option>
          <option value="side">Side by side</option>
          <option value="top">Large upper screen</option>
          <option value="lower">Large lower screen</option>
        </select></label>
      <button class="button bare" id="second" hidden><svg class="i" aria-hidden="true"><use
        href="#i-two"/></svg><span>Second player</span></button>
      <button class="button bare" id="show-moments" aria-expanded="false"
        aria-controls="moments"><svg class="i" aria-hidden="true"><use href="#i-pin"/></svg
        ><span>Moments</span></button>
      <span class="volume"><button class="button bare round" id="sound" aria-pressed="true"
        aria-label="Sound"><svg class="i" aria-hidden="true"><use href="#i-sound"/></svg></button
        ><input type="range" id="volume" min="0" max="100" step="5" aria-label="Volume"></span>
      <button class="button bare" id="show-settings"><svg class="i" aria-hidden="true"><use
        href="#i-set"/></svg><span>Settings</span></button>
      <button class="button bare" id="restart"><svg class="i" aria-hidden="true"><use
        href="#i-again"/></svg><span>Restart</span></button>
      <button class="button bare round" id="full" aria-label="Full screen"
        aria-pressed="false"><svg class="i" aria-hidden="true"><use href="#i-full"/></svg></button>
    </div>
  </header>

  <section class="stage" id="stage" aria-label="Game">
    <div id="screens" tabindex="0" role="application" aria-label="Game screen">
      <span id="made" aria-hidden="true"></span>
      <canvas id="upper" width="240" height="160"></canvas>
      <canvas id="lower" width="256" height="192" aria-label="Lower screen, can be touched"
        hidden></canvas>
      <div class="badge" id="badge" aria-hidden="true" hidden><svg class="i"><use
        href="#i-back"/></svg>Rewinding</div>
      <div class="badge" id="paused" aria-hidden="true" hidden><svg class="i"><use
        href="#i-pause"/></svg><span></span></div>
    </div>
    <p class="note" id="note" hidden></p>
    <div class="alarm" id="alarm" role="alert" hidden><p></p>
      <div class="row"><button class="button now" id="alarm-save">Export this save</button>
        <button class="button now" id="alarm-restore" hidden>Start from that save</button>
        <button class="button" id="alarm-close">Close</button></div></div>
    <div class="message" id="message" role="alert" hidden>
      <h2></h2><p></p>
      <progress id="progress" max="1" value="0" aria-label="Loading" hidden></progress>
      <div class="row"><button class="button now" id="again"></button>
        <button class="button" id="save-now">Export this save</button>
        <a class="button" id="back" href="#">Back to your games</a></div>
    </div>
    <aside class="moments" id="moments" aria-label="Saved moments" hidden>
      <div class="moments-top"><h2>Saved moments</h2>
        <button class="button bare" id="hide-moments">Close</button></div>
      <p id="no-moments">Keep a moment before something difficult. You can go back to it at
        any time, also on another day.</p>
      <ul id="moment-list"></ul>
      <details id="older-saves" hidden><summary>Older saves of the game</summary>
        <p>The game's own save, as it was before. Going back to one starts the game again
          with it. Where you are now is kept as a moment.</p>
        <ul id="save-list"></ul></details>
    </aside>
  </section>

  <div class="pads" id="pads" hidden>
    <div class="pad left">
      <button class="button small" data-hold="l2" hidden>L2</button>
      <button class="button small" data-hold="l">L</button>
      <div class="cross" id="cross">
        <button class="button" data-hold="up" aria-label="Up"><svg class="i"><use href="#i-arrow"/></svg></button>
        <button class="button" data-hold="left" aria-label="Left"><svg class="i"><use href="#i-arrow"/></svg></button>
        <button class="button" data-hold="right" aria-label="Right"><svg class="i"><use href="#i-arrow"/></svg></button>
        <button class="button" data-hold="down" aria-label="Down"><svg class="i"><use href="#i-arrow"/></svg></button>
      </div>
      <button class="button small" data-hold="select">Select</button>
    </div>
    <div class="pad right">
      <button class="button small" data-hold="r2" hidden>R2</button>
      <button class="button small" data-hold="r">R</button>
      <div class="faces">
        <button class="button" data-hold="x">X</button>
        <button class="button" data-hold="y">Y</button>
        <button class="button" data-hold="a">A</button>
        <button class="button" data-hold="b">B</button>
      </div>
      <button class="button small" data-hold="start">Start</button>
    </div>
  </div>

  <footer class="deck" id="deck">
    <button class="button back rewind" id="rewind"><svg class="i" aria-hidden="true"><use
      href="#i-back"/></svg><span>Hold to rewind</span><kbd id="rewind-key"></kbd></button>
    <div class="time">
      <canvas id="tape" tabindex="0" role="slider" aria-label="Go back in time"
        aria-valuemin="0" aria-valuemax="0" aria-valuenow="0"></canvas>
      <div class="whole"><span id="reach">0:00</span>
        <div class="bar" id="bar"><i id="bar-done"></i><i id="bar-at"></i></div>
        <span id="ago">now</span></div>
    </div>
    <div class="row">
      <button class="button" id="pause"><svg class="i" aria-hidden="true"><use
        href="#i-pause"/></svg><span>Pause</span></button>
      <div class="speeds" role="group" aria-label="Speed">
        <button class="button" data-speed="1" aria-pressed="true">1×</button
        ><button class="button" data-speed="2" aria-pressed="false">2×</button
        ><button class="button" data-speed="4" aria-pressed="false">4×</button></div>
      <button class="button" id="ai" aria-pressed="false" hidden><b aria-hidden="true">AI</b
        ><span>Let the AI play</span></button>
      <button class="button" id="keep"><svg class="i" aria-hidden="true"><use
        href="#i-pin"/></svg><span>Keep this moment</span></button>
      <button class="button back" id="both-back"><svg class="i" aria-hidden="true"><use
        href="#i-back"/></svg><span>Both go back a few seconds</span></button>
      <p id="far-line"></p>
    </div>
  </footer>
`;

export const DIALOGS = `<dialog id="restarting" aria-labelledby="restarting-title">
  <h2 id="restarting-title">Restart this game?</h2>
  <p id="restarting-words"></p>
  <form method="dialog" class="row"><button class="button" value="">Keep playing</button>
    <button class="button now" value="restart">Restart</button></form>
</dialog>

<dialog id="seconds" aria-labelledby="seconds-title">
  <h2 id="seconds-title">Who is the second player?</h2>
  <form method="dialog">
    <div class="who">
      <label id="with-ai"><input type="radio" name="who" value="ai"><span><b>The AI</b>
        <span id="ai-how"></span></span></label>
      <label><input type="radio" name="who" value="friend"><span><b>A friend beside you</b>
        <span id="friend-how"></span></span></label>
      <label id="with-far" hidden><input type="radio" name="who" value="far"><span><b>A friend over the
        internet (beta)</b> You send a link, and each of you plays on a device of your own. Not every
        network allows it.</span></label>
      <label><input type="radio" name="who" value="nobody"><span><b>Nobody</b>
        You play alone.</span></label>
      <label id="with-both"><input type="radio" name="who" value="both"><span><b>Just watch</b>
        The AI plays for both. Press any button during a round to take over.</span></label>
    </div>
    <label class="level" id="level-of">How well the AI plays
      <select class="field-of" id="level">
        <option value="1">Easy: it has only just begun to learn</option>
        <option value="2">Medium: it knows its way around</option>
        <option value="3">Hard: as good as it became</option>
      </select></label>
    <div class="row"><button class="button" type="button" id="seconds-cancel">Cancel</button>
      <button class="button now" value="play">Play</button></div>
  </form>
</dialog>

<dialog id="settings" aria-labelledby="settings-title">
  <div class="dialog-top"><h2 id="settings-title">Settings</h2>
    <form method="dialog"><button class="button" id="settings-done">Done</button></form></div>
  <div class="choices">
    <label class="for-ds">Screens
      <select class="field-of" data-setting="layout">
        <option value="auto">Best fit</option>
        <option value="stacked">One above the other</option>
        <option value="side">Side by side</option>
        <option value="top">Large upper screen</option>
        <option value="lower">Large lower screen</option>
      </select></label>
    <label>Picture size
      <select class="field-of" data-setting="size">
        <option value="best">Best fit</option>
        <option value="whole">Whole steps only</option>
        <option value="fill">As large as possible</option>
      </select></label>
    <label>Picture shape
      <select class="field-of" data-setting="shape">
        <option value="console">As on the console</option>
        <option value="square">Square dots</option>
      </select></label>
    <label>Picture look
      <select class="field-of" data-setting="look">
        <option value="clean">Clean</option>
        <option value="console">Like its old screen</option>
      </select></label>
    <label>On-screen buttons
      <select class="field-of" data-setting="buttons">
        <option value="auto">On touch screens</option>
        <option value="on">Always</option>
        <option value="off">Never</option>
      </select></label>
    <label id="feel" hidden>Vibrate with them
      <select class="field-of" data-setting="vibrate">
        <option value="off">No</option>
        <option value="on">Yes</option>
      </select></label>
  </div>
  <h3>Keys</h3>
  <p id="key-help">Choose one, then press the new key.</p>
  <div class="keys" id="key-list"></div>
  <p class="pad-help" id="own-keys"></p>
  <div id="friend-keys" hidden><h3>Keys of the second player</h3>
    <div class="keys" id="friend-list"></div></div>
  <p class="pad-help">A gamepad works as soon as you press one of its buttons. Its left trigger
    rewinds, its right trigger plays fast.</p>
  <div class="row"><button class="button" id="first-keys">Use the first keys again</button>
    <button class="button" id="restart-too">Restart this game…</button></div>
</dialog>`;
