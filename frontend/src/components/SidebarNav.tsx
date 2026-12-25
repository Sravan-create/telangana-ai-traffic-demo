import React from 'react';
import {
  Eye,
  GitBranch,
  GitCompareArrows,
  LayoutGrid,
  PanelLeftClose,
  PanelLeftOpen,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import {
  ConnectorState,
  NavViewId,
  ROLE_META,
  RbacRole,
  TierId,
} from '../types';

interface SidebarNavProps {
  activeView: NavViewId;
  onSelectView: (view: NavViewId) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  connector: ConnectorState;
  activeTier: TierId;
  activeRole: RbacRole;
  onSelectRole: (role: RbacRole) => void;
}

export const SidebarNav: React.FC<SidebarNavProps> = ({
  activeView,
  onSelectView,
  collapsed,
  onToggleCollapse,
  mobileOpen,
  onCloseMobile,
  connector,
  activeRole,
  onSelectRole,
}) => {
  const monitoringItems: Array<{
    id: NavViewId;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    pill?: string;
    pillTone?: string;
  }> = [
    {
      id: 'overview',
      label: 'Operations Dashboard',
      icon: LayoutGrid,
    },
    {
      id: 'connectors',
      label: 'Corridor Connectors',
      icon: GitCompareArrows,
      pill: connector.connected ? 'ON' : undefined,
      pillTone: 'bg-emerald-50 text-emerald-700',
    },
    {
      id: 'decisions',
      label: 'AI Decision Runs',
      icon: GitBranch,
    },
    {
      id: 'yolo_demo',
      label: 'YOLO Vision Demo',
      icon: Eye,
      pill: 'M4 ANE',
      pillTone: 'bg-blue-50 text-blue-700',
    },
  ];

  const configurationItems: Array<{
    id: NavViewId;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    pill?: string;
    pillTone?: string;
  }> = [
    {
      id: 'policy',
      label: 'Policy & Thresholds',
      icon: SlidersHorizontal,
    },
  ];

  const handleNavClick = (view: NavViewId) => {
    onSelectView(view);
    if (mobileOpen) onCloseMobile();
  };

  const roleMeta = ROLE_META[activeRole];

  const renderSection = (
    title: string,
    items: typeof monitoringItems,
    isCompact: boolean
  ) => (
    <div className="space-y-1">
      {!isCompact && (
        <div className="px-3 pt-2 pb-1 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
          {title}
        </div>
      )}
      {items.map((item) => {
        const Icon = item.icon;
        const active = activeView === item.id;
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => handleNavClick(item.id)}
            data-nav-view={item.id}
            title={item.label}
            className={`group flex w-full items-center rounded-lg text-left text-[13px] font-medium transition ${
              isCompact ? 'justify-center p-2.5' : 'justify-between gap-2.5 px-3 py-2'
            } ${
              active
                ? 'bg-blue-50 text-blue-700 border border-blue-100/90 font-semibold shadow-[0_1px_2px_rgba(37,99,235,0.06)]'
                : 'border border-transparent text-slate-600 hover:bg-slate-100/80 hover:text-slate-900'
            }`}
          >
            <div className={`flex items-center ${isCompact ? '' : 'gap-2.5 min-w-0'}`}>
              <Icon
                className={`h-4 w-4 shrink-0 ${
                  active ? 'text-blue-600' : 'text-slate-500 group-hover:text-slate-700'
                }`}
              />
              {!isCompact && <span className="truncate">{item.label}</span>}
            </div>
            {!isCompact && item.pill && (
              <span
                className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                  item.pillTone || 'bg-slate-100 text-slate-600'
                }`}
              >
                {item.pill}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );

  const renderBrandMark = () => (
    <div className="flex items-center gap-2.5 min-w-0">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-slate-900 via-blue-900 to-blue-700 text-white shadow-sm">
        <svg viewBox="0 0 24 24" className="h-4.5 w-4.5" fill="none">
          <path d="M4 17L10 5L14 13L17 8L20 17H4Z" stroke="currentColor" strokeWidth="1.9" strokeLinejoin="round" />
          <circle cx="17.5" cy="5.5" r="2" fill="#34D399" />
        </svg>
      </div>
      <div className="min-w-0 leading-tight">
        <div className="truncate text-[13px] font-extrabold tracking-tight text-slate-900">
          TELANGANA ICCC
        </div>
        <div className="truncate text-[11px] font-medium text-slate-500">
          Hyderabad Traffic AI
        </div>
      </div>
    </div>
  );

  const renderAdministrationFooter = (isCompact: boolean) => {
    if (isCompact) {
      return (
        <div className="border-t border-slate-200/80 p-2.5 flex justify-center">
          <div
            title={`${activeRole} (${roleMeta.badge})`}
            className="flex h-9 w-9 items-center justify-center rounded-full bg-slate-200/90 text-xs font-bold text-slate-700"
          >
            {roleMeta.initials}
          </div>
        </div>
      );
    }

    return (
      <div className="border-t border-slate-200/80 p-3">
        <div className="px-1 pb-2 text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
          Administration
        </div>
        <div className="flex items-center gap-2.5 rounded-xl bg-slate-50/90 border border-slate-200/80 px-2.5 py-2">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-200 text-xs font-bold text-slate-700">
            {roleMeta.initials}
          </div>
          <div className="min-w-0 flex-1">
            <label htmlFor="sidebar-rbac-role" className="sr-only">
              Operator Role
            </label>
            <select
              id="sidebar-rbac-role"
              data-testid="rbac-role-select"
              value={activeRole}
              onChange={(e) => onSelectRole(e.target.value as RbacRole)}
              className="w-full cursor-pointer truncate bg-transparent text-xs font-semibold text-slate-900 focus:outline-none"
            >
              {(Object.keys(ROLE_META) as RbacRole[]).map((role) => (
                <option key={role} value={role} className="bg-white text-slate-900">
                  {role}
                </option>
              ))}
            </select>
            <div className="truncate text-[11px] text-slate-500">{roleMeta.badge}</div>
          </div>
        </div>
      </div>
    );
  };

  return (
    <>
      {/* Mobile / Tablet Slide-Over Drawer (< 1024px) */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/35 backdrop-blur-[2px]"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside
            aria-label="Mobile Navigation Drawer"
            data-testid="mobile-sidebar-drawer"
            className="relative z-10 flex h-full w-72 max-w-[85vw] flex-col justify-between border-r border-slate-200 bg-white shadow-2xl"
          >
            <div>
              <div className="flex h-14 items-center justify-between border-b border-slate-200/80 px-4">
                {renderBrandMark()}
                <button
                  type="button"
                  onClick={onCloseMobile}
                  data-testid="mobile-sidebar-close"
                  aria-label="Close navigation menu"
                  className="rounded-lg border border-slate-200 bg-slate-50 p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="space-y-4 p-3">
                {renderSection('Monitoring', monitoringItems, false)}
                {renderSection('Configuration', configurationItems, false)}
              </div>
            </div>
            {renderAdministrationFooter(false)}
          </aside>
        </div>
      )}

      {/* Desktop Full-Height Collapsible Sidebar (>= 1024px) */}
      <aside
        aria-label="ICCC Sidebar Navigation"
        data-testid="desktop-sidebar"
        data-collapsed={collapsed ? 'true' : 'false'}
        className={`hidden lg:flex lg:h-screen shrink-0 flex-col justify-between border-r border-slate-200/80 bg-[#F7F9FC]/95 backdrop-blur-sm transition-all duration-200 ${
          collapsed ? 'w-[72px]' : 'w-60'
        }`}
      >
        <div className="flex flex-col">
          {/* Top Brand Bar */}
          <div
            className={`flex h-14 items-center border-b border-slate-200/80 ${
              collapsed ? 'justify-center px-2' : 'justify-between px-3.5'
            }`}
          >
            {!collapsed && renderBrandMark()}
            <button
              type="button"
              onClick={onToggleCollapse}
              data-testid="sidebar-collapse-toggle"
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition hover:bg-slate-100 hover:text-slate-900"
            >
              {collapsed ? (
                <PanelLeftOpen className="h-3.5 w-3.5" />
              ) : (
                <PanelLeftClose className="h-3.5 w-3.5" />
              )}
            </button>
          </div>

          <div className="space-y-4 p-2.5">
            {renderSection('Monitoring', monitoringItems, collapsed)}
            {renderSection('Configuration', configurationItems, collapsed)}
          </div>
        </div>

        {renderAdministrationFooter(collapsed)}
      </aside>
    </>
  );
};
