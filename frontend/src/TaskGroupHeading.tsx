import { useTranslation } from 'react-i18next';

export default function TaskGroupHeading({ repo, count }: { repo: string; count: number }) {
  const { i18n } = useTranslation();
  const en = (i18n.resolvedLanguage || i18n.language).startsWith('en');
  return <li className="task-group-heading">
    <strong>{repo || (en ? 'Other tasks' : '기타 할 일')}</strong>
    <span>{count}{!en && '건'}</span>
  </li>;
}
