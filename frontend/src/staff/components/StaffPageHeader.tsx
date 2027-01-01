import { ArrowLeft } from 'lucide-react';
import type { ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';

import { Button } from '@/components/ui/button';
import { StudioBreadcrumb, type BreadcrumbCrumb } from '@/missions/components/StudioBreadcrumb';
import { ApplicationsAlert } from '@/staff/components/ApplicationsAlert';

interface StaffPageHeaderProps {
  /** The pages above this one, Staff first. The last is where Back goes on a page opened
   *  directly, with nothing behind it in the tab. */
  parents: readonly BreadcrumbCrumb[];
  title: string;
  /** Buttons at the right of the title row. */
  actions?: ReactNode;
  className?: string;
}

/** The top of every staff page: the trail up, a Back arrow beside the title, and the red
 *  alert while a character application waits. Back returns to the page staff came from, so
 *  a filtered list comes back as they left it. */
export function StaffPageHeader({
  parents,
  title,
  actions,
  className = 'mb-6',
}: StaffPageHeaderProps) {
  const navigate = useNavigate();
  const up = parents[parents.length - 1]?.to ?? '/staff';
  // React Router numbers its entries in the tab (`idx`, 0 for the first). A filter that
  // replaces the entry keeps its number, so a page opened directly still reads 0 there.
  const goBack = () => {
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    if (idx > 0) navigate(-1);
    else navigate(up);
  };

  return (
    <div className={className}>
      <StudioBreadcrumb crumbs={[...parents, { label: title }]} />
      <div className="mt-2 flex items-center gap-2">
        <Button variant="ghost" size="icon" aria-label="Back" title="Back" onClick={goBack}>
          <ArrowLeft className="h-5 w-5" />
        </Button>
        <h1 className="text-2xl font-bold">{title}</h1>
        {actions && <div className="ml-auto flex items-center gap-2">{actions}</div>}
      </div>
      <ApplicationsAlert />
    </div>
  );
}
