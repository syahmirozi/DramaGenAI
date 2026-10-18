import { Fragment } from "react";
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { href } from "@/lib/router";

/** Publish › … › current page. */
export function PublishCrumbs({ trail, current }: { trail?: { label: string; to: string }[]; current: string }) {
  return (
    <Breadcrumb>
      <BreadcrumbList>
        <BreadcrumbItem><BreadcrumbLink href={href("publish")}>Publish</BreadcrumbLink></BreadcrumbItem>
        {trail?.map((t) => (
          <Fragment key={t.to}>
            <BreadcrumbSeparator />
            <BreadcrumbItem><BreadcrumbLink href={href(t.to)} className="max-w-40 truncate">{t.label}</BreadcrumbLink></BreadcrumbItem>
          </Fragment>
        ))}
        <BreadcrumbSeparator />
        <BreadcrumbItem><BreadcrumbPage className="max-w-56 truncate">{current}</BreadcrumbPage></BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  );
}
