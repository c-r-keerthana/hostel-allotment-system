import { useAuth } from '../../context/AuthContext';
import { Menu, UserCircle } from 'lucide-react';

export default function Navbar({ onMenuClick }) {
  const { userRole, user } = useAuth();

  return (
    <header className="h-16 sm:h-20 bg-surface-container-lowest/90 backdrop-blur-md border-b border-outline-variant/20 flex items-center justify-between px-4 sm:px-8 flex-shrink-0 sticky top-0 z-10 shadow-sm shadow-primary/5">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={onMenuClick}
          className="lg:hidden p-2 -ml-1 rounded-md text-primary hover:bg-surface-container transition-colors"
          aria-label="Open navigation menu"
        >
          <Menu className="h-6 w-6" />
        </button>
        <div className="font-serif text-lg sm:text-2xl text-primary font-medium tracking-tight truncate">
          {userRole === 'admin' ? 'System Administration' :
           userRole === 'advisor' ? 'Class Advisor Portal' :
           userRole === 'warden' ? 'Warden Portal' :
           'Student Dashboard'}
        </div>
      </div>

      <div className="flex items-center gap-3 sm:gap-4 bg-surface px-3 sm:px-4 py-1.5 sm:py-2 rounded-md border border-outline-variant/20 shrink-0">
        <div className="text-right hidden sm:block">
          <p className="font-sans text-sm font-semibold text-primary">{user?.email}</p>
          <p className="font-sans text-xs font-medium text-on-surface-variant tracking-wider uppercase mt-0.5">{userRole}</p>
        </div>
        <div className="h-8 w-8 sm:h-9 sm:w-9 bg-primary/10 rounded-full flex items-center justify-center text-primary">
          <UserCircle className="h-5 w-5 sm:h-6 sm:w-6" />
        </div>
      </div>
    </header>
  );
}
