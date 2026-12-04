import { Briefcase, Cpu, Globe, Trophy } from 'lucide-react';
import { CATEGORY_STYLE_MAP, type NewsCategory } from '../types/news.ts';

interface CategoryIconProps {
  category: NewsCategory;
  className?: string;
}

export function CategoryIcon({
  category,
  className = 'h-3.5 w-3.5',
}: CategoryIconProps) {
  switch (category) {
    case 'World':
      return <Globe className={className} aria-hidden="true" />;
    case 'Sports':
      return <Trophy className={className} aria-hidden="true" />;
    case 'Business':
      return <Briefcase className={className} aria-hidden="true" />;
    case 'Sci/Tech':
      return <Cpu className={className} aria-hidden="true" />;
  }
}

interface CategoryBadgeProps {
  category: NewsCategory;
  size?: 'sm' | 'md';
}

export function CategoryBadge({ category, size = 'md' }: CategoryBadgeProps) {
  const styles = CATEGORY_STYLE_MAP[category];
  const sizeClasses =
    size === 'sm'
      ? 'px-2 py-0.5 text-xs gap-1'
      : 'px-2.5 py-1 text-xs font-semibold gap-1.5';

  return (
    <span
      className={`inline-flex items-center rounded-full border font-medium tracking-wide ${sizeClasses} ${styles.badgeClass}`}
    >
      <CategoryIcon
        category={category}
        className={size === 'sm' ? 'h-3 w-3 shrink-0' : 'h-3.5 w-3.5 shrink-0'}
      />
      <span>{styles.label}</span>
    </span>
  );
}
