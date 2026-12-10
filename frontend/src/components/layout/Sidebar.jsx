import { NavLink } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import {
  LayoutDashboard, FileText, User, Building2,
  Users, BookOpen, CheckSquare, LogOut, Settings, UserX, X
} from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import api from '../../services/api';
import ritLogo from '../../assets/ritlnew.png';

const NAV_CONFIG = {
  student: [
    { label: 'Dashboard', icon: LayoutDashboard, to: '/student/dashboard' },
    { label: 'My Profile', icon: User, to: '/student/profile' },
    { label: 'Apply for Hostel', icon: FileText, to: '/student/apply' },
    { label: 'Application Status', icon: CheckSquare, to: '/student/status' },
  ],
  advisor: [
    { label: 'Dashboard', icon: LayoutDashboard, to: '/advisor/dashboard' },
    { label: 'Applications', icon: FileText, to: '/advisor/applications' },
  ],
  admin: [
    { label: 'Dashboard', icon: LayoutDashboard, to: '/admin/dashboard' },
    { label: 'Advisors', icon: Users, to: '/admin/advisors' },
    { label: 'Classes', icon: BookOpen, to: '/admin/classes' },
    { label: 'Hostels', icon: Building2, to: '/admin/hostels' },
    { label: 'Wardens', icon: Users, to: '/admin/wardens' },
    { label: 'All Applications', icon: FileText, to: '/admin/applications' },
    { label: 'Settings', icon: Settings, to: '/admin/settings' },
  ],
  warden: [
    { label: 'Dashboard', icon: LayoutDashboard, to: '/warden/dashboard' },
    { label: 'Applications', icon: FileText, to: '/warden/applications' },
    { label: 'Run Allotment', icon: CheckSquare, to: '/warden/allotment' },
    { label: 'Results', icon: FileText, to: '/warden/results' },
    { label: 'Manage Residents', icon: UserX, to: '/warden/residents' },
  ],
};

export default function Sidebar({ isOpen = false, onClose }) {
  const { userRole, signOut } = useAuth();

  const { data: configs } = useQuery({
    queryKey: ['system-configs', userRole],
    queryFn: () =>
      api.get(userRole === 'student' || userRole === 'advisor' ? '/student/config' : '/admin/config')
        .then(r => r.data.data),
    enabled: !!userRole,
    staleTime: 600000,
  });

  const isRegistrationClosed =
    userRole === 'student' &&
    configs?.application_deadline &&
    new Date() > new Date(configs.application_deadline);

  const rawNavItems = NAV_CONFIG[userRole] || [];
  const navItems = isRegistrationClosed
    ? rawNavItems.filter(item => item.to !== '/student/apply')
    : rawNavItems;

  return (
    <>
      {/* Mobile backdrop */}
      {isOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/40 backdrop-blur-xs lg:hidden"
          onClick={onClose}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-40 w-64 bg-surface-container-lowest border-r border-outline-variant/20 flex flex-col h-screen shrink-0 shadow-ambient shadow-primary-fixed/5 transform transition-transform duration-200 ease-in-out lg:static lg:translate-x-0 ${
          isOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        {/* Logo */}
        <div className="p-6 border-b border-surface-container flex-shrink-0 flex items-center justify-between gap-2">
          <div className="flex-1 flex justify-center bg-primary rounded-md px-4 py-3 shadow-inner">
            <img src={ritLogo} alt="RIT Kottayam" className="h-[44px] w-auto object-contain" />
          </div>
          <button
            type="button"
            onClick={onClose}
            className="lg:hidden p-2 rounded-md text-on-surface-variant hover:bg-surface-container"
            aria-label="Close navigation menu"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Nav */}
        <nav className="flex-1 px-4 py-6 space-y-1.5 overflow-y-auto">
          {navItems.map(({ label, icon: Icon, to }) => (
            <NavLink
              key={to}
              to={to}
              onClick={onClose}
              className={({ isActive }) =>
                `flex items-center gap-3 px-4 py-3 rounded-md text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-surface-container-low text-primary font-semibold shadow-sm shadow-primary/5'
                    : 'text-on-surface-variant hover:bg-surface hover:text-primary hover:shadow-sm'
                }`
              }
            >
              <Icon className="h-5 w-5 shrink-0" />
              {label}
            </NavLink>
          ))}
        </nav>

        {/* Sign out */}
        <div className="p-4 border-t border-surface-container flex-shrink-0">
          <button
            onClick={signOut}
            className="flex items-center gap-3 w-full px-4 py-3 text-sm text-error font-medium hover:bg-error/10 rounded-md transition-colors"
          >
            <LogOut className="h-5 w-5" />
            Secure Sign Out
          </button>
        </div>
      </aside>
    </>
  );
}
