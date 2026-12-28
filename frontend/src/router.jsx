import { createBrowserRouter } from 'react-router-dom';
import Layout from './components/Layout.jsx';
import SectionPage from './components/SectionPage.jsx';
import Books from './pages/Books.jsx';
import BillReview from './pages/BillReview.jsx';
import Delivery from './pages/Delivery.jsx';
import Disputes from './pages/Disputes.jsx';
import Gstr2b from './pages/Gstr2b.jsx';
import PayCalendar from './pages/PayCalendar.jsx';
import PriceWatch from './pages/PriceWatch.jsx';
import Login from './pages/Login.jsx';
import NewDashboard from './pages/NewDashboard.jsx';
import More from './pages/More.jsx';
import Notifications from './pages/Notifications.jsx';
import Scan from './pages/Scan.jsx';
import Settings from './pages/Settings.jsx';
import Signup from './pages/Signup.jsx';
import Stock from './pages/Stock.jsx';
import SupplierLink from './pages/SupplierLink.jsx';
import Today from './pages/Today.jsx';
import Udhaar from './pages/Udhaar.jsx';

export const routes = [
  { path: '/login', element: <Login /> },
  { path: '/signup', element: <Signup /> },
  { path: '/s/:token', element: <SupplierLink /> },
  // Standalone full-width page: outside Layout, so no phone-width shell or bottom nav.
  { path: '/new-dashboard', element: <NewDashboard /> },
  {
    element: <Layout />,
    children: [
      { path: '/', element: <Today /> },
      { path: '/scan', element: <Scan /> },
      { path: '/scan/:id/delivery', element: <Delivery /> },
      { path: '/notifications', element: <Notifications tab="notifications" /> },
      { path: '/needs-a-look', element: <Notifications tab="needs-a-look" /> },
      { path: '/needs-a-look/:id', element: <BillReview /> },
      { path: '/books', element: <Books /> },
      { path: '/more', element: <More /> },
      { path: '/more/gstr2b', element: <Gstr2b /> },
      { path: '/more/pay-calendar', element: <PayCalendar /> },
      { path: '/more/disputes', element: <Disputes /> },
      { path: '/more/stock', element: <Stock /> },
      { path: '/more/price-watch', element: <PriceWatch /> },
      { path: '/more/udhaar', element: <Udhaar /> },
      { path: '/more/settings', element: <Settings /> },
    ],
  },
];

export const createAppRouter = () => createBrowserRouter(routes);
