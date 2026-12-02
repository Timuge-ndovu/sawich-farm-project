import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import { RequireRole } from './auth'
import { About, Contact, Login, Products, Register, ResetPassword, TenderDetail, Tenders } from './pages/public'
import { Cart, MyApplications, MyOrders, OrderDetail } from './pages/customer'
import { WorkerIntake, WorkerOrders } from './pages/worker'
import { AdminDashboard, AdminOrders } from './pages/admin'
import { AdminInventory, AdminProducts, AdminReports, AdminTenders, AdminUsers } from './pages/admin2'

const only = (roles, el) => <RequireRole roles={roles}>{el}</RequireRole>

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<About />} />
        <Route path="products" element={<Products />} />
        <Route path="tenders" element={<Tenders />} />
        <Route path="tenders/:id" element={<TenderDetail />} />
        <Route path="contact" element={<Contact />} />
        <Route path="login" element={<Login />} />
        <Route path="register" element={<Register />} />
        <Route path="reset-password" element={<ResetPassword />} />

        <Route path="cart" element={only(['CUSTOMER'], <Cart />)} />
        <Route path="orders" element={only(['CUSTOMER'], <MyOrders />)} />
        <Route path="orders/:id" element={only(['CUSTOMER', 'WORKER', 'ADMIN'], <OrderDetail />)} />
        <Route path="my-tenders" element={only(['CUSTOMER'], <MyApplications />)} />

        <Route path="worker" element={only(['WORKER', 'ADMIN'], <WorkerIntake />)} />
        <Route path="worker/orders" element={only(['WORKER'], <WorkerOrders />)} />

        <Route path="admin" element={only(['ADMIN'], <AdminDashboard />)} />
        <Route path="admin/orders" element={only(['ADMIN'], <AdminOrders />)} />
        <Route path="admin/products" element={only(['ADMIN'], <AdminProducts />)} />
        <Route path="admin/inventory" element={only(['ADMIN'], <AdminInventory />)} />
        <Route path="admin/tenders" element={only(['ADMIN'], <AdminTenders />)} />
        <Route path="admin/users" element={only(['ADMIN'], <AdminUsers />)} />
        <Route path="admin/reports" element={only(['ADMIN'], <AdminReports />)} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
