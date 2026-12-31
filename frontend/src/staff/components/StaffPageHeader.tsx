import { ArrowLeft } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';

import { Button } from '@/components/ui/button';
import { StudioBreadcrumb, type BreadcrumbCrumb } from '@/missions/components/StudioBreadcrumb';
import { ApplicationsAlert } from '@/staff/components/ApplicationsAlert';

interface StaffPageHeaderProps {
  /** The pages above this one, Staff first. The last is where Back goes on a page opened
   *  directly, with nothing behind it in the tab. */
  parents: readonly BreadcrumbCrumb[];
  title: string;
  className?: string;
}

/** The top of every staff page: the trail up, a Back arrow beside the title, and the red
 *  alert while a character application waits. Back returns to the page staff came from, so
 *  a filtered list comes back as they left it. */
export function StaffPageHeader({ parents, title, className = 'mb-6' }: StaffPageHeaderProps) {
  const navigate = useNavigate();
  const { key } = useLocation();
  const up = parents[parents.length - 1]?.to ?? '/staff';
  // React Router names the first page of a tab 'default': there is nothing to go back to.
  const goBack = () => (key === 'default' ? navigate(up) : navigate(-1));

  return (
    <div className={className}>
      <StudioBreadcrumb className="mb-2" crumbs={[...parents, { label: title }]} />
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="icon" aria-label="Back" title="Back" onClick={goBack}>
          <ArrowLeft className="h-5 w-5" />
        </Button>
        <h1 className="text-2xl font-bold">{title}</h1>
      </div>
      <ApplicationsAlert />
    </div>
  );
}
