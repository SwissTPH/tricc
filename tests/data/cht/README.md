# CHT app helpers

`stph-extras.js` and `nools-extras.js` are the helpers a CHT app's `tasks.js` loads next to the
task modules TRICC writes for `start: on: follow_up` (`get_task_js`): `injectDataFromForm` copies
the listed fields of the earlier report into the next form's inputs. Copied from the Global
ALMANACH CHT app (`global-almanach/L4/`, release 0603). Copy both next to the generated modules.
