import type { Task } from './types';

type LinkedTask = Pick<Task, 'text' | 'github_issue'>;

export function taskTitle(task: LinkedTask) {
  const ref = task.github_issue;
  const [prefix] = task.text.split(/\s+/, 1);
  if (!ref || prefix.toLowerCase() !== ref.toLowerCase()) return task.text;
  return task.text.slice(prefix.length).trimStart() || task.text;
}

export function taskGroups<T extends LinkedTask>(tasks: T[]) {
  const groups = new Map<string, T[]>();
  for (const task of tasks) {
    const repo = task.github_issue?.split('#')[0].toLowerCase() ?? '';
    const rows = groups.get(repo);
    if (rows) rows.push(task);
    else groups.set(repo, [task]);
  }
  if (groups.size - Number(groups.has('')) < 2) return [{ repo: null, rows: tasks }];
  return Array.from(groups, ([repo, rows]) => ({ repo, rows }));
}
