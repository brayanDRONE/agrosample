/**
 * Componente principal de la aplicación
 */

import { BrowserRouter as Router, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import Login from './components/Login';
import ProtectedRoute from './components/ProtectedRoute';
import AdminDashboard from './components/admin/AdminDashboard';
import EstablishmentManagement from './components/admin/EstablishmentManagement';
import AdminProfile from './components/admin/AdminProfile';
import ThemeEditor from './components/admin/ThemeEditor';
import DashboardOptions from './components/DashboardOptions';
import InspectionApp from './components/InspectionApp';
import BatchDescriptionApp from './components/BatchDescriptionApp';
import SdpValidationApp from './components/SdpValidationApp';
import SdpMexicoValidationApp from './components/SdpMexicoValidationApp';
import CherryChinaValidationApp from './components/CherryChinaValidationApp';
import StoneFruitValidationApp from './components/StoneFruitValidationApp';
import DispatchFlatFileApp from './components/DispatchFlatFileApp';
import DispatchPdfUploadApp from './components/DispatchPdfUploadApp';
import LandingPage from './pages/LandingPage';
import MaintenanceMode from './components/MaintenanceMode';
import './App.css';

// 🔧 FLAG DE MANTENIMIENTO - Cambiar a false para habilitar la aplicación
const MAINTENANCE_MODE = false;

function AppRoutes() {
  const { user, isSuperAdmin } = useAuth();
  const location = useLocation();
  const loginAccess = new URLSearchParams(location.search).get('access');
  const allowLogin = loginAccess === 'admin';

  // Si está en modo de mantenimiento, mostrar solo esa página
  if (MAINTENANCE_MODE) {
    return (
      <Routes>
        <Route path="*" element={<MaintenanceMode />} />
      </Routes>
    );
  }

  return (
    <Routes>
      {/* Ruta pública - Login */}
      <Route 
        path="/login" 
        element={
          user ? (
            <Navigate to={isSuperAdmin() ? '/admin' : '/dashboard'} replace />
          ) : !allowLogin ? (
            <Navigate to="/" replace />
          ) : (
            <Login />
          )
        } 
      />

      {/* Rutas de administrador */}
      <Route
        path="/admin"
        element={
          <ProtectedRoute requireSuperAdmin={true}>
            <AdminDashboard />
          </ProtectedRoute>
        }
      />
      <Route
        path="/admin/establishments"
        element={
          <ProtectedRoute requireSuperAdmin={true}>
            <EstablishmentManagement />
          </ProtectedRoute>
        }
      />
      <Route
        path="/admin/perfil"
        element={
          <ProtectedRoute requireSuperAdmin={true}>
            <AdminProfile />
          </ProtectedRoute>
        }
      />
      <Route
        path="/admin/themes/:establishmentId"
        element={
          <ProtectedRoute requireSuperAdmin={true}>
            <ThemeEditor />
          </ProtectedRoute>
        }
      />

      {/* Dashboard - Selector de opciones post-login */}
      <Route
        path="/dashboard"
        element={
          <ProtectedRoute>
            <DashboardOptions />
          </ProtectedRoute>
        }
      />

      {/* Ruta protegida para la aplicación de muestreo */}
      <Route
        path="/muestreo"
        element={
          <ProtectedRoute>
            <InspectionApp />
          </ProtectedRoute>
        }
      />

      {/* Ruta protegida para planilla de descripción de lote */}
      <Route
        path="/planilla-descripcion"
        element={
          <ProtectedRoute>
            <BatchDescriptionApp />
          </ProtectedRoute>
        }
      />

      {/* Ruta protegida para validación de SDP */}
      <Route
        path="/validacion-sdp"
        element={
          <ProtectedRoute>
            <SdpValidationApp />
          </ProtectedRoute>
        }
      />
      <Route
        path="/validacion-sdp-mexico"
        element={
          <ProtectedRoute>
            <SdpMexicoValidationApp />
          </ProtectedRoute>
        }
      />

      {/* Ruta protegida para validación de cerezas para China */}
      <Route
        path="/validacion-cereza-china"
        element={
          <ProtectedRoute>
            <CherryChinaValidationApp />
          </ProtectedRoute>
        }
      />

      <Route
        path="/validacion-carozo"
        element={<ProtectedRoute><StoneFruitValidationApp /></ProtectedRoute>}
      />

      {/* Ruta protegida para el módulo de despacho con carga de PDF */}
      <Route
        path="/plano-despacho"
        element={
          <ProtectedRoute>
            <DispatchPdfUploadApp />
          </ProtectedRoute>
        }
      />

      {/* Ruta raíz - mostrar LandingPage */}
      <Route
        path="/"
        element={<LandingPage />}
      />

      {/* Redirección por defecto */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function App() {
  return (
    <Router>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </Router>
  );
}

export default App;
