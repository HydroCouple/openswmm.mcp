API Reference
=============

This section provides auto-generated API documentation for every public
module in the ``openswmm_mcp`` package.

.. contents:: Modules
   :local:
   :depth: 1

Core Modules
------------

openswmm_mcp
~~~~~~~~~~~~

.. automodule:: openswmm_mcp
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.server
~~~~~~~~~~~~~~~~~~~

The FastMCP composition root: registers the core (and optional gym) tools and
mounts the resource, prompt and skill sub-servers.

.. automodule:: openswmm_mcp.server
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.config
~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.config
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.session
~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.session
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.dependencies
~~~~~~~~~~~~~~~~~~~~~~~~~

Cross-tool dependency helpers (session lookups, state guards, engine
acquisition).

.. automodule:: openswmm_mcp.dependencies
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.errors
~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.errors
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.auth
~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.auth
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.catalog
~~~~~~~~~~~~~~~~~~~~

Addressing, value coercion and JSON serialization over ``openswmm.engine.catalog``.

.. automodule:: openswmm_mcp.catalog
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.project
~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.project
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.resources
~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.resources
   :members:
   :undoc-members:
   :show-inheritance:

Tools
-----

openswmm_mcp.tools.model
~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.tools.model
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.tools.access
~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.tools.access
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.tools.results
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.tools.results
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.tools.scenario
~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.tools.scenario
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.tools.gym
~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.tools.gym
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.tools.code
~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.tools.code
   :members:
   :undoc-members:
   :show-inheritance:

Gym support
-----------

The environment spec layer (``EnvConfig``, the kind registry and the env
manager) lives in ``openswmm_gymnasium.spec``; these modules add storage,
background jobs and the tool implementations.

openswmm_mcp.gym_support.store
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.gym_support.store
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.gym_support.jobs
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.gym_support.jobs
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.gym_support.config_tools
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.gym_support.config_tools
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.gym_support.run_tools
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.gym_support.run_tools
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.gym_support.score_tools
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.gym_support.score_tools
   :members:
   :undoc-members:
   :show-inheritance:

Prompts and skills
------------------

openswmm_mcp.prompts.workflows
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.prompts.workflows
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.skills
~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.skills
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp.skills.installed
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp.skills.installed
   :members:
   :undoc-members:
   :show-inheritance:

openswmm_mcp._util.validation
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: openswmm_mcp._util.validation
   :members:
   :undoc-members:
   :show-inheritance:
