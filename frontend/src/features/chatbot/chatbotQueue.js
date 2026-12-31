import { apiErrorMessage } from '../../services/api'
import { SIGNED_OUT } from '../../utils/session'
import { chatbotApi } from './chatbotApi'

/* The question that is being answered and those that wait for it. They live outside the page, so leaving it
   changes nothing. The tab also keeps a copy for a reload, until everything is sent or the person logs out. */

const SAVED = 'opsforge_opsmind_queue'
const CHECK_EVERY = 5000
// The server gives up on an answer after less than five minutes.
const CHECKS = 60
const NOTHING = { attempt: null, queue: [], checking: undefined }

let state = NOTHING
// Counts the logouts: what was started before one does not go on after it.
let round = 0
const listeners = new Set()

function keepCopy() {
  const { attempt, queue } = state
  const messages = [attempt, ...queue]
    .filter(message => message?.conversation)
    .map(({ key, text, context, attachment, conversation }) => ({ key, text, context, attachment, conversationId: conversation.id }))
  try {
    // First out with the old copy: when the new one does not fit, the queue only lasts until the page is reloaded.
    sessionStorage.removeItem(SAVED)
    if (messages.length) sessionStorage.setItem(SAVED, JSON.stringify(messages))
  } catch {
    // The same when the browser allows no storage at all.
  }
}

function readCopy() {
  try {
    const messages = JSON.parse(sessionStorage.getItem(SAVED))
    return Array.isArray(messages) ? messages : []
  } catch {
    return []
  }
}

function change(part, answer) {
  state = { ...state, ...part }
  keepCopy()
  for (const listener of listeners) listener(state, answer)
}

/** Tells the listener what there is now, and then every change. An answer comes with its conversation. */
export function followQueue(listener) {
  listeners.add(listener)
  listener(state)
  return () => listeners.delete(listener)
}

export const queueNow = () => state

const isWaiting = () => Boolean(state.checking || (state.attempt && !state.attempt.failure))

/** Send a question now. `begin` creates its conversation when it has none yet.
    A retry sends the same key, so the server never answers a question twice. */
export async function deliver(message, begin) {
  const started = round
  let sent = { ...message, failure: '' }
  change({ attempt: sent })
  try {
    const conversation = message.conversation ?? await begin(message)
    if (started !== round) return
    sent = { ...sent, conversation }
    change({ attempt: sent })
    const turn = await chatbotApi.send(conversation.id, {
      message: message.text, client_message_id: message.key, context: message.context,
      ...(message.attachment && { attachment: message.attachment }),
    })
    if (started !== round) return
    change({ attempt: null }, { conversation, turn })
    sendNext()
  } catch (failure) {
    if (started !== round) return
    change({ attempt: { ...sent, failure: apiErrorMessage(failure, 'No answer arrived. Check your connection, then try again.') } })
  }
}

function sendNext() {
  const [next, ...others] = state.queue
  if (!next) return
  change({ queue: others })
  void deliver(next)
}

export function enqueue(message) {
  change({ queue: [...state.queue, message] })
  // The answer can have arrived by now, or the question before failed: then this one goes on.
  if (!isWaiting()) sendNext()
}

export function dequeue(key) {
  change({ queue: state.queue.filter(message => message.key !== key) })
}

export function forgetConversation(conversationId) {
  change({ queue: state.queue.filter(message => message.conversation.id !== conversationId) })
}

/** Give up the failed question and those queued behind it in the same conversation. */
export function dropFailed() {
  if (!state.attempt?.failure) return
  forgetConversation(state.attempt.conversation?.id)
  change({ attempt: null })
  sendNext()
}

/** Whether the server still writes in this conversation. Questions that it already has leave the queue. */
async function stillAnswering(conversation, started) {
  try {
    const turns = await chatbotApi.check(conversation.id)
    if (started !== round) return false
    const known = new Set(turns.map(turn => turn.client_message_id))
    const turn = turns.at(-1)
    change({ queue: state.queue.filter(message => !known.has(message.key)) }, turn && { conversation, turn })
    return turn?.status === 'running'
  } catch {
    // Sending the question shows what is wrong, with a way to try again.
    return false
  }
}

/** After a reload: go on with the questions of conversations that this account still has. */
export async function restoreQueue(conversations) {
  if (state !== NOTHING) return
  const queue = readCopy().flatMap(({ conversationId, ...message }) => {
    const conversation = conversations.find(item => item.id === conversationId)
    return conversation && message.key && message.text ? [{ ...message, conversation }] : []
  })
  if (!queue.length) return
  const started = round
  const { conversation } = queue[0]
  change({ queue, checking: conversation.id })
  for (let left = CHECKS; left > 0 && await stillAnswering(conversation, started); left -= 1) {
    await new Promise(resolve => { setTimeout(resolve, CHECK_EVERY) })
  }
  if (started !== round) return
  change({ checking: undefined })
  sendNext()
}

export function clearQueue() {
  round += 1
  change(NOTHING)
  state = NOTHING
}

globalThis.addEventListener?.(SIGNED_OUT, clearQueue)
