// The sidebar shared by every screen, plus the local copies of React.
// Kept as a script so the screens also open straight from disk.
(() => {
  const nav = new Blob([String.raw`<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Sidebar navigation</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<style>
body{margin:0}
</style>
</helmet>
<nav aria-label="Project" style="box-sizing: border-box; width: 100%; background: var(--sb, #F6F0E7); color: var(--ink, #2B211C); font-family: 'Source Serif 4', Georgia, serif; display: flex; flex-direction: column; gap: 14px; padding: 12px 8px 16px">
  <div style="display: flex; align-items: center; gap: 8px; padding: 4px 10px">
    <span class="pr sm" role="img" aria-label="Arachne" style="width: 52px; height: 48px; margin: -4px 0 -2px -4px"><i class="p"></i><i class="k"></i></span><svg class="cleanmark" aria-hidden="true" width="44" height="44" viewBox="0 0 64 64" style="flex: none"><g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round"><g><path d="M20.500 15C13 5 7 10 5 19"></path><path d="M19 23C10 14 4 22 3 32"></path><path d="M20 32C11 26 6 34 6 45"></path><path d="M24 41C16 37 13 46 14 58"></path></g><g transform="matrix(-1 0 0 1 64 0)"><path d="M20.500 15C13 5 7 10 5 19"></path><path d="M19 23C10 14 4 22 3 32"></path><path d="M20 32C11 26 6 34 6 45"></path><path d="M24 41C16 37 13 46 14 58"></path></g></g><path d="M32 7C22 7 17.500 15 18.500 25C19.500 36 24 47 32 47C40 47 44.500 36 45.500 25C46.500 15 42 7 32 7Z" fill="currentColor"></path><path d="M32 14C29 20 24 21.500 23.500 27C23.500 35.500 27.500 43 32 43C36.500 43 40.500 35.500 40.500 27C40 21.500 35 20 32 14Z" style="fill: rgb(var(--mis-rgb))"></path></svg><span style="font: 700 1.375rem/1.1 'Fraunces', Georgia, serif; letter-spacing: -0.01em">Arachne</span>
  </div>
  <button type="button" style="display: flex; align-items: center; gap: 10px; width: 100%; min-height: 40px; padding: 0 10px; background: transparent; border: 0; border-radius: 6px; color: inherit; text-align: left; cursor: pointer; font-family: 'Source Serif 4', Georgia, serif">
    <span aria-hidden="true" style="flex: 0 0 auto; width: 24px; height: 24px; border-radius: 5px; background: var(--acc, #C2441F); color: var(--on-accent, #FFFDF9); font: 600 0.875rem/24px 'Source Serif 4', Georgia, serif; text-align: center">P</span>
    <span style="flex: 1 1 auto; display: flex; flex-direction: column">
      <span style="font: 600 0.9375rem/1.25 'Source Serif 4', Georgia, serif">Pantry tracker</span>
      <span style="font: 400 0.875rem/1.25 'Source Serif 4', Georgia, serif; color: var(--ink2, #6B5B51)">Milestone 1 · Pilot</span>
    </span>
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m4 6 4 4 4-4"></path></svg>
  </button>
  <ul style="list-style: none; margin: 0; padding: 0"><li><a href="Main.dc.html" aria-current="{{st.home.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.home.fg}}; font-weight: {{st.home.fw}}; background: {{st.home.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 9.5 10 4l7 5.5V16a1 1 0 0 1-1 1h-3.5v-4.5h-5V17H4a1 1 0 0 1-1-1z"></path></svg>Overview</a></li></ul>
  <div role="group" aria-label="Plan" style="display: flex; flex-direction: column; gap: 2px">
    <span aria-hidden="true" style="padding: 0 10px 2px; font: 600 0.875rem/1.4 'Source Serif 4', Georgia, serif; color: var(--ink2, #6B5B51)">Plan</span>
    <ul style="list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 1px">
      <li><a href="Brainstorm.dc.html" aria-current="{{st.brainstorm.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.brainstorm.fg}}; font-weight: {{st.brainstorm.fw}}; background: {{st.brainstorm.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="6" height="6" rx="1"></rect><rect x="11" y="11" width="6" height="6" rx="1"></rect><path d="M9 6h3a2 2 0 0 1 2 2v3"></path></svg>Brainstorm</a></li>
      <li><a href="Research.dc.html" aria-current="{{st.research.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.research.fg}}; font-weight: {{st.research.fw}}; background: {{st.research.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="9" r="5"></circle><path d="m13 13 4 4"></path></svg>Research</a></li>
      <li><a href="Spec.dc.html" aria-current="{{st.design.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.design.fg}}; font-weight: {{st.design.fw}}; background: {{st.design.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 3h7l3 3v11H5z"></path><path d="M8 9h4M8 12h4"></path></svg>Specs</a></li>
      <li><a href="Roadmap.dc.html" aria-current="{{st.roadmap.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.roadmap.fg}}; font-weight: {{st.roadmap.fw}}; background: {{st.roadmap.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="4" height="12" rx="1"></rect><rect x="8" y="4" width="4" height="8" rx="1"></rect><rect x="13" y="4" width="4" height="10" rx="1"></rect></svg>Roadmap</a></li>
    </ul>
  </div>
  <div role="group" aria-label="Make" style="display: flex; flex-direction: column; gap: 2px">
    <span aria-hidden="true" style="padding: 0 10px 2px; font: 600 0.875rem/1.4 'Source Serif 4', Georgia, serif; color: var(--ink2, #6B5B51)">Make</span>
    <ul style="list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 1px">
      <li><a href="Build.dc.html" aria-current="{{st.build.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.build.fg}}; font-weight: {{st.build.fw}}; background: {{st.build.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 16h14M5 16V8l5-4 5 4v8M8.5 16v-4h3v4"></path></svg>Build<span aria-label="live" style="margin-left: auto; width: 8px; height: 8px; border-radius: 4px; background: var(--acc, #C2441F)"></span></a></li>
      <li><a href="Agents.dc.html" aria-current="{{st.agents.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.agents.fg}}; font-weight: {{st.agents.fw}}; background: {{st.agents.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="14" height="10" rx="2"></rect><path d="m7 9 2 1.5L7 12M11 12h2"></path></svg>Agents<span style="margin-left: auto; font: 400 0.875rem/1 'Source Serif 4', Georgia, serif; color: var(--ink2, #6B5B51)">2</span></a></li>
    </ul>
  </div>
  <div role="group" aria-label="Decide and learn" style="display: flex; flex-direction: column; gap: 2px">
    <span aria-hidden="true" style="padding: 0 10px 2px; font: 600 0.875rem/1.4 'Source Serif 4', Georgia, serif; color: var(--ink2, #6B5B51)">Decide and learn</span>
    <ul style="list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 1px">
      <li><a href="NeedsYou.dc.html" aria-current="{{st.needs.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.needs.fg}}; font-weight: {{st.needs.fw}}; background: {{st.needs.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="10" cy="10" r="7"></circle><path d="M10 6.5v4M10 13.5v.01"></path></svg>Needs you<span style="margin-left: auto; min-width: 18px; height: 18px; padding: 0 5px; box-sizing: border-box; border-radius: 9px; background: var(--warn, #F6C445); color: var(--ink, #2B211C); font: 600 0.8125rem/18px 'Source Serif 4', Georgia, serif; text-align: center">3</span></a></li>
      <li><a href="Learn.dc.html" aria-current="{{st.learn.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.learn.fg}}; font-weight: {{st.learn.fw}}; background: {{st.learn.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 5.5 10 3l7 2.5-7 2.5z"></path><path d="M6 7v4.5c0 1.2 1.8 2.5 4 2.5s4-1.3 4-2.5V7"></path></svg>Learn</a></li>
    </ul>
  </div>
  <div role="group" aria-label="Across projects" style="display: flex; flex-direction: column; gap: 2px">
    <span aria-hidden="true" style="padding: 0 10px 2px; font: 600 0.875rem/1.4 'Source Serif 4', Georgia, serif; color: var(--ink2, #6B5B51)">Across projects</span>
    <ul style="list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 1px">
      <li><a href="Library.dc.html" aria-current="{{st.library.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.library.fg}}; font-weight: {{st.library.fw}}; background: {{st.library.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 3.5h3v13H4zM8.5 3.5h3v13h-3zM13 4.2l2.8-.7 2.4 12.4-2.8.7z"></path></svg>Library<span style="margin-left: auto; min-width: 18px; height: 18px; padding: 0 5px; box-sizing: border-box; border-radius: 9px; background: var(--acc50, #FCE9DF); color: var(--acc900, #8A2C12); font: 600 0.8125rem/18px 'Source Serif 4', Georgia, serif; text-align: center">3</span></a></li>
    </ul>
  </div>
  <div style="display: flex; flex-direction: column; gap: 4px; padding: 0 10px">
    <span style="padding-bottom: 2px; font: 600 0.875rem/1.4 'Source Serif 4', Georgia, serif; color: var(--ink2, #6B5B51)">Hosts</span>
    <span style="display: flex; align-items: center; gap: 8px; font: 400 0.875rem/1.5 'Source Serif 4', Georgia, serif"><span style="width: 8px; height: 8px; border-radius: 4px; background: var(--good, #3A8A55)"></span>MacBook · 1 running</span>
    <span style="display: flex; align-items: center; gap: 8px; font: 400 0.875rem/1.5 'Source Serif 4', Georgia, serif"><span style="width: 8px; height: 8px; border-radius: 4px; background: var(--good, #3A8A55)"></span>Cloud · 1 running</span>
    <span style="display: flex; align-items: center; gap: 8px; font: 400 0.875rem/1.5 'Source Serif 4', Georgia, serif; color: var(--ink2, #6B5B51)"><span style="width: 8px; height: 8px; box-sizing: border-box; border-radius: 4px; border: 1px solid currentColor"></span>Home server · offline</span>
    <a href="Settings.dc.html" style="padding-top: 2px; font: 500 0.875rem/1.4 'Source Serif 4', Georgia, serif; color: var(--ink, #2B211C)">Manage hosts</a>
  </div>
  <div style="display: flex; flex-direction: column; gap: 1px">
    <a href="Settings.dc.html" aria-current="{{st.settings.cur}}" style="display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 6px; text-decoration: none; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; color: {{st.settings.fg}}; font-weight: {{st.settings.fw}}; background: {{st.settings.bg}}"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="10" cy="10" r="2.6"></circle><path d="M10 2.5v2.2M10 15.3v2.2M2.5 10h2.2M15.3 10h2.2M4.7 4.7l1.6 1.6M13.7 13.7l1.6 1.6M15.3 4.7l-1.6 1.6M6.3 13.7l-1.6 1.6"></path></svg>Settings</a>
    <button type="button" style="display: flex; align-items: center; gap: 10px; width: 100%; min-height: 32px; padding: 0 10px; background: transparent; border: 0; border-radius: 6px; color: var(--ink2, #6B5B51); text-align: left; font: 400 0.9375rem/1.3 'Source Serif 4', Georgia, serif; cursor: pointer"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 5 2.5 10 7 15M13 5l4.5 5L13 15M11 3.5 9 16.5"></path></svg><span>Open in VS Code</span></button>
  </div>
</nav>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{"active":{"editor":"enum","options":["home","brainstorm","research","design","roadmap","build","agents","needs","learn","library","settings"],"default":"home"},"dark":{"editor":null},"onToggleTheme":{"editor":null},"mat":{"editor":null},"onPickMat":{"editor":null},"reduce":{"editor":null},"onToggleReduce":{"editor":null},"$preview":{"width":248,"height":960}}'>
class Component extends DCLogic {
  renderVals() {
    const a = this.props.active ?? 'home';
    const own = this.state || {};
    const st = {};
    ['home','brainstorm','research','design','roadmap','build','agents','needs','learn','library','settings'].forEach((k) => {
      const on = k === a;
      st[k] = { bg: on ? 'var(--sbact, rgba(43,33,28,0.07))' : 'transparent', fg: on ? 'var(--ink, #2B211C)' : 'var(--ink2, #6B5B51)', fw: on ? '600' : '400', cur: on ? 'page' : undefined };
    });
    const dark = this.props.onToggleTheme ? !!this.props.dark : !!own.dark;
    const toggle = this.props.onToggleTheme ?? (() => this.setState({ dark: !dark }));
    const mat = this.props.onPickMat ? (this.props.mat || 'green') : (own.mat || 'green');
    const pk = {}, ring = {}, on = {};
    ['green','black','blue','cream'].forEach((k) => {
      pk[k] = this.props.onPickMat ? () => this.props.onPickMat(k) : () => this.setState({ mat: k });
      ring[k] = k === mat ? '2px solid var(--ink, #2B211C)' : 'none';
      on[k] = k === mat;
    });
    const reduce = this.props.onToggleReduce ? !!this.props.reduce : !!own.reduce;
    const toggleReduce = this.props.onToggleReduce ?? (() => this.setState({ reduce: !reduce }));
    return { st, dark, light: !dark, toggle, label: dark ? 'Light mode' : 'Dark mode', pk, ring, on, reduce, toggleReduce, swBg: reduce ? 'var(--ink, #2B211C)' : 'var(--line2, #E0D3C2)', swJustify: reduce ? 'flex-end' : 'flex-start' };
  }
}
</script>
</body>
</html>`], { type: "text/html" });
  const navUrl = URL.createObjectURL(nav);
  window.__resourceBlobs = { [navUrl]: nav };
  window.__resources = {
    "./Nav.dc.html": navUrl,
    "https://cdn.jsdelivr.net/npm/react@18.3.1/umd/react.production.min.js": "assets/react.production.min.js",
    "https://cdn.jsdelivr.net/npm/react-dom@18.3.1/umd/react-dom.production.min.js": "assets/react-dom.production.min.js",
  };
})();
