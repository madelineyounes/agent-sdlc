// Work out the Code map from the coordinator's file list, without the page.

// Who uses each file, the reverse of each file's imports.
export function usersOf(files) {
  const users = new Map(files.map(({ path }) => [path, []]));
  for (const { path, uses } of files) for (const used of uses) users.get(used)?.push(path);
  return users;
}

// The files a change could reach: those that use it, then those that use them.
export function impact(files, path) {
  const users = usersOf(files);
  const paths = Array.isArray(path) ? path : [path];
  const changed = new Set(paths);
  const direct = [...new Set(paths.flatMap(key => users.get(key) ?? []))].filter(key => !changed.has(key));
  const seen = new Set([...paths, ...direct]);
  const reached = [];
  // A for...of loop also visits what is pushed while it runs.
  const queue = [...direct];
  for (const next of queue) {
    for (const user of users.get(next) ?? []) {
      if (seen.has(user)) continue;
      seen.add(user);
      reached.push(user);
      queue.push(user);
    }
  }
  return { direct: [...direct].sort(), reached: reached.sort() };
}

// Which files to draw: marked work and the selected file, with their neighbours,
// and everything a change to the selected file reaches.
export function focus(files, selected, limit = 40) {
  const byPath = new Map(files.map(file => [file.path, file]));
  const users = usersOf(files);
  const centre = files.filter(file => file.state || file.path === selected).map(({ path }) => path);
  const start = centre.length ? centre
    : [...files].sort((one, two) => connections(two, users) - connections(one, users)).slice(0, 12).map(({ path }) => path);
  const shown = new Set(start);
  if (selected) {
    const { direct, reached } = impact(files, selected);
    for (const path of [...direct, ...reached]) if (shown.size < limit) shown.add(path);
  }
  for (const path of start) {
    for (const near of [...(byPath.get(path)?.uses ?? []), ...(users.get(path) ?? [])]) {
      if (shown.size >= limit) break;
      shown.add(near);
    }
  }
  return files.filter(({ path }) => shown.has(path)).slice(0, limit);
}

function connections(file, users) {
  return file.uses.length + (users.get(file.path)?.length ?? 0);
}

// Place files that use others on the left and what they use on the right.
export function layers(files) {
  const byPath = new Map(files.map(file => [file.path, file]));
  const height = new Map();
  const measure = (path, trail) => {
    if (height.has(path)) return height.get(path);
    if (trail.has(path)) return 0;
    trail.add(path);
    const below = byPath.get(path).uses.filter(used => byPath.has(used)).map(used => measure(used, trail));
    trail.delete(path);
    const found = below.length ? 1 + Math.max(...below) : 0;
    height.set(path, found);
    return found;
  };
  files.forEach(({ path }) => measure(path, new Set()));
  const most = Math.max(0, ...height.values());
  const columns = Array.from({ length: most + 1 }, () => []);
  for (const file of files) columns[most - height.get(file.path)].push(file);
  return columns.map(column => column.sort((one, two) => one.path.localeCompare(two.path)));
}

export function fileName(path) {
  return path.slice(path.lastIndexOf("/") + 1);
}
