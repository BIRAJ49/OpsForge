import { useState } from 'react'
import { Link } from 'react-router-dom'

function buttonClasses(variant, size, className) {
  return `forge-button forge-button--${variant} forge-button--${size} ${className}`
}

function animateButtonPress(event) {
  const button = event.currentTarget
  if (
    event.defaultPrevented ||
    button.matches(':disabled, [aria-disabled="true"]') ||
    !button.closest('.workspace-user') ||
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  ) return

  const ripple = button.querySelector('.forge-button-ripple')
  if (!ripple?.animate) return

  const { left, top, width, height } = button.getBoundingClientRect()
  const keyboard = event.type === 'click'
  const x = keyboard ? width / 2 : event.clientX - left
  const y = keyboard ? height / 2 : event.clientY - top
  const radius = Math.hypot(Math.max(x, width - x), Math.max(y, height - y))

  ripple.getAnimations().forEach((animation) => animation.cancel())
  ripple.style.setProperty('--ripple-x', `${x}px`)
  ripple.style.setProperty('--ripple-y', `${y}px`)
  ripple.style.setProperty('--ripple-size', `${radius * 2}px`)
  ripple.animate(
    [{ scale: 0.08, opacity: 0.24 }, { scale: 1, opacity: 0 }],
    { duration: 380, easing: 'cubic-bezier(.18, .72, .24, 1)' },
  )
}

function handleButtonPointerDown(event, onPointerDown) {
  onPointerDown?.(event)
  if (event.isPrimary && event.button === 0) animateButtonPress(event)
}

function ButtonContent({ children, icon: Icon, loading }) {
  return (
    <>
      <span className="forge-button-feedback" aria-hidden="true"><span className="forge-button-ripple" /></span>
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
  onPointerDown,
  ...props
}) {
  const [internalLoading, setInternalLoading] = useState(false)
  const isLoading = loading || internalLoading
  const isDisabled = disabled || isLoading

  async function handleClick(event) {
    if (isDisabled) return
    if (event.detail === 0) animateButtonPress(event)
    if (!onClick) return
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
      onPointerDown={(event) => handleButtonPointerDown(event, onPointerDown)}
      type={props.type || (onClick ? 'button' : 'submit')}
      {...props}
    >
      <ButtonContent icon={icon} loading={isLoading}>{children}</ButtonContent>
    </button>
  )
}

export function ButtonLink({ children, variant = 'primary', size = 'md', className = '', icon, onClick, onPointerDown, ...props }) {
  function handleClick(event) {
    if (event.detail === 0) animateButtonPress(event)
    onClick?.(event)
  }

  return (
    <Link
      className={buttonClasses(variant, size, className)}
      onClick={handleClick}
      onPointerDown={(event) => handleButtonPointerDown(event, onPointerDown)}
      {...props}
    >
      <ButtonContent icon={icon}>{children}</ButtonContent>
    </Link>
  )
}
