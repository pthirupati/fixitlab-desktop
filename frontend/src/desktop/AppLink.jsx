import { Link, useInRouterContext } from 'react-router-dom'

/** An in-app link that changes page without reloading the app. */
export default function AppLink({ to, children, ...props }) {
  return useInRouterContext()
    ? <Link to={to} {...props}>{children}</Link>
    : <a href={to} {...props}>{children}</a>
}
