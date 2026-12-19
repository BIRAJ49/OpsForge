import { useState } from 'react'
import { Link } from 'react-router-dom'

function buttonClasses(variant, size, className) {
  return `forge-button forge-button--${variant} forge-button--${size} ${className}`.trim()
}

function ButtonContent({ children, icon: Icon, loading }) {
  return (
    <>
      {loading ? <span className="forge-button-spinner" aria-hidden="true" /> : Icon ? <Icon className="forge-button-icon" aria-hidden="true" /> : null}
      {children}
    </>
  )
}

export function Button({
  children,
  variant = 'primary',
  size = 'md',
  className = '',
  icon,
  loading = false,
  disabled,
  onClick,
  ...props
}) {
  const [internalLoading, setInternalLoading] = useState(false)
  const isLoading = loading || internalLoading
  const isDisabled = disabled || isLoading

  async function handleClick(event) {
    if (isDisabled || !onClick) return
    const result = onClick(event)
    if (result && typeof result.then === 'function') {
      try {
        setInternalLoading(true)
        await result
      } finally {
        setInternalLoading(false)
      }
    }
  }

  return (
    <button
      className={buttonClasses(variant, size, className)}
      disabled={isDisabled}
      aria-busy={isLoading || undefined}
      onClick={handleClick}
      type={props.type || (onClick ? 'button' : 'submit')}
      {...props}
    >
      <ButtonContent icon={icon} loading={isLoading}>{children}</ButtonContent>
    </button>
  )
}

export function ButtonLink({ children, variant = 'primary', size = 'md', className = '', icon, ...props }) {
  return (
    <Link className={buttonClasses(variant, size, className)} {...props}>
      <ButtonContent icon={icon}>{children}</ButtonContent>
    </Link>
  )
}
