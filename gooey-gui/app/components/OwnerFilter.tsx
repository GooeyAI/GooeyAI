import { Link } from "@remix-run/react";

import type { SurfaceTabData } from "@gooey-types/history_page_props";

// the "Just me | <workspace>" toggle, shared by the History and Usage pages
export function OwnerFilter({ options }: { options: SurfaceTabData[] }) {
  if (options.length === 0) return null;
  return (
    <div className="btn-group min-w-0" role="group">
      {options.map((option) => (
        <Link
          key={option.id}
          to={option.href}
          className={
            "btn btn-sm d-flex align-items-center gap-2 text-nowrap " +
            (option.active ? "btn-secondary" : "btn-outline-secondary")
          }
        >
          {option.icon && (
            <span
              className="d-inline-flex align-items-center flex-shrink-0"
              aria-hidden="true"
              dangerouslySetInnerHTML={{ __html: option.icon }}
            />
          )}
          {/* only a workspace name can be arbitrarily long, and the server caps it
              at 30 characters; "Just me" is two words and never truncates, which
              is also what stops it shrinking - a label that can ellipsize lets its
              button shrink to nothing */}
          <span className={option.id === "all" ? "text-truncate" : ""}>
            {option.title}
          </span>
        </Link>
      ))}
    </div>
  );
}
