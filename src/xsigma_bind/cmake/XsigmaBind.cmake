# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

# xbind_add_bindings(<target> CONFIG <xbind.toml> [overrides...])
# xbind_add_bindings(<target> PREFIX        <macro prefix>          # DATETIME
# (reads DATETIME_EXPOSE, ...) [NAMESPACE    <C++ namespace>]        # datetime
# [PACKAGE      <python import name>]   # example.dates (default:
# lower-case target) [MODULE       <module name>]          # DateTime (default:
# <target>) [EXCEL_PREFIX <prefix>]               # DT [VERSION      <library
# version>]      # default: PROJECT_VERSION [LANGUAGES    <lang>...] # python
# (default), capi, csharp, java, excel [INCLUDE_DIR <dir>...] #
# default: ${CMAKE_CURRENT_SOURCE_DIR}/include [HEADERS      <header>...] #
# default: every header under INCLUDE_DIR that # uses <PREFIX>_EXPOSE [IMPORTS
# <api.json|package>...] # dependencies whose types are reused, not rebound: #
# an api.json, or an installed Python package [IMPORT_JARS  <jar>...] # Java:
# the jars of those dependencies [IMPORT_ASSEMBLIES <dll>...]  # C#: the
# assemblies of those dependencies [EXTENSIONS_DIR <dir>]                #
# default: bindings/extensions if it exists [TEMPLATES_DIR  <dir>] # default:
# bindings/templates if it exists [LICENSE_HEADER <file>] # optional plain text
# for generated source files [OUTPUT_DIR   <dir>] # default:
# ${CMAKE_CURRENT_BINARY_DIR}/xsigma_bind [INSTALL]) # install the package
# (component: the language)
#
# A static library is linked into each module, so every package has its own copy
# of the library's global state. When <target> is a SHARED library, the package
# of <target> ships it (with the shared libraries of this build that it links
# to), and the packages that import this one load that same copy: link them to a
# shared build of <target> too, under the same target name. Excel add-ins need a
# static library.
#
# Generation is a custom command that depends on the public headers, the
# extension files and the generator itself; everything goes to the build tree.
# For Python the result is <target>_PYTHON_DIR/<package path>/ holding
# __init__.py and the extension module, importable with
# PYTHONPATH=<target>_PYTHON_DIR. That directory is <OUTPUT_DIR>/python, or
# <OUTPUT_DIR>/python/$<CONFIG> with a multi-config generator (the variable then
# holds the generator expression).
#
# <target> may be a compiled library, a header-only INTERFACE library or an
# imported one.
#
# For capi the result is the shared library <target>_CAPI_DIR/<module>_capi and
# its C headers in <OUTPUT_DIR>/c/include. For java it is <target>_JAR, which
# holds that shared library for the platform it was built on; it needs JDK 22
# (or 21, see README). For csharp it is the assembly <target>_ASSEMBLY, with
# the C ABI library and the shared libraries it needs in the same folder
# (<target>_CSHARP_DIR); it needs .NET 8 or later (the runtime and a C#
# compiler, see XSIGMA_BIND_CSC). For excel it is the add-in <target>_XLL.
#
# Targets: <target>_bindings_model (api.json), <target>_python (the pybind11
# module), <target>_capi (the C ABI library), <target>_java (the jar),
# <target>_csharp (the assembly), <target>_excel (the add-in). Variables:
# <target>_API_JSON, <target>_PYTHON_DIR, <target>_CAPI_DIR, <target>_JAR,
# <target>_ASSEMBLY, <target>_CSHARP_DIR, <target>_XLL.
#
# xsigma_add_python_interpreter(<name> <target>...)
#
# Adds the executable <name>: a Python interpreter that finds the Python modules
# of those targets in this build tree, for use in a C++ debugger (<name>
# script.py, <name> -m pytest). Building it builds the modules. Call it after
# xsigma_add_bindings, in the same directory or below. It uses the standard
# library and the installed packages of Python3_EXECUTABLE, needs a shared
# libpython (without one it warns and adds no target) and is not installed.
#
# xsigma_add_binding_tests(<target> [DIRECTORY <dir>])
#
# Adds the tests in <dir>/Python, <dir>/Java, <dir>/CSharp and <dir>/Excel (default:
# Testing) to ctest, for each language of <target> built. See the function.

include_guard(GLOBAL)

# Cache entries, not plain variables: include_guard(GLOBAL) skips this file in
# every directory after the first, and several libraries of one build call
# xsigma_add_bindings from their own.
set(_XSIGMA_BIND_CMAKE_DIR "${CMAKE_CURRENT_LIST_DIR}" CACHE INTERNAL "")
get_filename_component(_xsb_package_dir "${CMAKE_CURRENT_LIST_DIR}" DIRECTORY)
get_filename_component(_xsb_site_dir "${_xsb_package_dir}" DIRECTORY)
set(_XSIGMA_BIND_PACKAGE_DIR "${_xsb_package_dir}" CACHE INTERNAL "")
set(_XSIGMA_BIND_SITE_DIR "${_xsb_site_dir}" CACHE INTERNAL "")

set(XSIGMA_BIND_LIBCLANG
    "$ENV{XSIGMA_BIND_LIBCLANG}"
    CACHE
      FILEPATH
      "libclang used by XBind (empty: auto-detect, see xbind info)"
)

function(_xsigma_bind_command out_var)
  # PYTHONPATH points at the site-packages this file was installed into, so the
  # matching generator (and its pinned dependencies) is used.
  set(_cmd "${CMAKE_COMMAND}" -E env "PYTHONPATH=${_XSIGMA_BIND_SITE_DIR}")
  set(_libclang "${XSIGMA_BIND_LIBCLANG}")
  # Not given: with clang or clang-cl, the libclang of the LLVM that compiles the library
  # parses the same system headers; the wheel's older one may not.
  if(NOT _libclang AND CMAKE_CXX_COMPILER MATCHES "[Cc]lang")
    get_filename_component(_cc_dir "${CMAKE_CXX_COMPILER}" DIRECTORY)
    foreach(_name libclang.dll libclang.so libclang.dylib)
      if(NOT _libclang AND EXISTS "${_cc_dir}/${_name}")
        set(_libclang "${_cc_dir}/${_name}")
      endif()
    endforeach()
  endif()
  if(_libclang)
    list(APPEND _cmd "XSIGMA_BIND_LIBCLANG=${_libclang}")
  endif()
  list(APPEND _cmd "${Python3_EXECUTABLE}" -m xsigma_bind)
  set(${out_var} "${_cmd}" PARENT_SCOPE)
endfunction()

# The api.json shipped inside an installed binding package (found without
# importing it).
function(_xsigma_bind_package_model package out_var)
  execute_process(
    COMMAND
      "${Python3_EXECUTABLE}" -c "import importlib.util as u, pathlib, sys
try:
    s = u.find_spec(sys.argv[1])
except ModuleNotFoundError:
    s = None
p = pathlib.Path(s.origin).with_name('api.json') if s and s.origin else None
print(p.as_posix() if p and p.is_file() else '')" "${package}"
    OUTPUT_VARIABLE _path
    OUTPUT_STRIP_TRAILING_WHITESPACE
  )
  if(NOT _path)
    message(
      FATAL_ERROR
        "xsigma_add_bindings: IMPORTS ${package}: no installed Python package "
        "of that name ships an api.json (looked with ${Python3_EXECUTABLE})"
    )
  endif()
  set(${out_var} "${_path}" PARENT_SCOPE)
endfunction()

# The shared libraries that api.json files say other packages ship: a list of
# <name>=<package>.
function(_xsigma_bind_shipped out_var)
  set(_all)
  foreach(_json IN LISTS ARGN)
    # A model of this build may not have been written yet.
    get_property(_here GLOBAL PROPERTY "_XSIGMA_BIND_SHIPPED_${_json}" SET)
    if(_here)
      get_property(_found GLOBAL PROPERTY "_XSIGMA_BIND_SHIPPED_${_json}")
      list(APPEND _all ${_found})
    elseif(EXISTS "${_json}")
      file(READ "${_json}" _text)
      string(JSON _count ERROR_VARIABLE _none LENGTH "${_text}" libraries)
      if(NOT _none AND _count GREATER 0)
        math(EXPR _last "${_count} - 1")
        foreach(_i RANGE ${_last})
          string(JSON _name MEMBER "${_text}" libraries ${_i})
          string(JSON _package GET "${_text}" libraries "${_name}")
          list(APPEND _all "${_name}=${_package}")
        endforeach()
      endif()
    endif()
  endforeach()
  list(REMOVE_DUPLICATES _all)
  set(${out_var} "${_all}" PARENT_SCOPE)
endfunction()

# Adds the library targets that <target> links to, and itself, to the global
# property <found>, dependencies first.
function(_xsigma_bind_walk target found)
  if(target MATCHES
     "^\\$<(LINK_ONLY|BUILD_INTERFACE|BUILD_LOCAL_INTERFACE):(.+)>$"
  )
    set(target "${CMAKE_MATCH_2}")
  endif()
  if(NOT TARGET "${target}")
    return()
  endif()
  get_target_property(_alias ${target} ALIASED_TARGET)
  if(_alias)
    set(target ${_alias})
  endif()
  get_property(_seen GLOBAL PROPERTY ${found}_SEEN)
  if(target IN_LIST _seen)
    return()
  endif()
  set_property(GLOBAL APPEND PROPERTY ${found}_SEEN ${target})
  get_target_property(_links ${target} INTERFACE_LINK_LIBRARIES)
  get_target_property(_kind ${target} TYPE)
  get_target_property(_is_imported ${target} IMPORTED)
  if(NOT _kind STREQUAL "INTERFACE_LIBRARY" AND NOT _is_imported)
    get_target_property(_private ${target} LINK_LIBRARIES)
    list(APPEND _links ${_private})
  endif()
  foreach(_link IN LISTS _links)
    _xsigma_bind_walk("${_link}" ${found})
  endforeach()
  set_property(GLOBAL APPEND PROPERTY ${found} ${target})
endfunction()

# Sorts the shared libraries that <target> needs: _own, which its package ships,
# and _others, a list of <name>=<package>, which packages it imports ship.
function(_xsigma_bind_libraries target)
  _xsigma_bind_shipped(_others ${ARGN})
  set_property(GLOBAL PROPERTY _XSIGMA_BIND_WALK)
  set_property(GLOBAL PROPERTY _XSIGMA_BIND_WALK_SEEN)
  _xsigma_bind_walk(${target} _XSIGMA_BIND_WALK)
  get_property(_found GLOBAL PROPERTY _XSIGMA_BIND_WALK)
  set(_own)
  foreach(_lib IN LISTS _found)
    string(REGEX REPLACE "^.*::" "" _name "${_lib}")
    get_target_property(_kind ${_lib} TYPE)
    get_target_property(_is_imported ${_lib} IMPORTED)
    set(_package "${_others}")
    list(FILTER _package INCLUDE REGEX "^${_name}=")
    string(REGEX REPLACE "^.*=" "" _package "${_package}")
    if(_package AND _kind STREQUAL "STATIC_LIBRARY")
      message(
        WARNING
          "xsigma_add_bindings(${target}): ${_lib} is static here, but the package "
          "${_package} ships it as a shared library. Their global state will not be "
          "shared; build ${_lib} as a shared library here too"
      )
    elseif(_kind STREQUAL "SHARED_LIBRARY" AND NOT _package)
      if(_is_imported)
        if(XSB_INSTALL)
          message(
            "  Not in the package  : ${_lib}, a shared library from elsewhere"
          )
        endif()
      else()
        list(APPEND _own ${_lib})
      endif()
    endif()
  endforeach()
  set(_own "${_own}" PARENT_SCOPE)
  set(_others "${_others}" PARENT_SCOPE)
endfunction()

# Makes ${_own} and the module <module> find each other, and the libraries in
# ${_others}, when they are moved together. <root>: path from the module to the
# directory of the packages, or empty when all packages share one directory.
function(_xsigma_bind_rpath module root)
  if(WIN32)
    return() # the directory of the module is searched, then the libraries
             # already loaded
  endif()
  set(_origin "$ORIGIN")
  if(APPLE)
    set(_origin "@loader_path")
  endif()
  set(_paths "${_origin}")
  if(root)
    foreach(_other IN LISTS _others)
      string(REGEX REPLACE "^.*=" "" _path "${_other}")
      string(REPLACE "." "/" _path "${_path}")
      list(APPEND _paths "${_origin}/${root}/${_path}")
    endforeach()
    list(REMOVE_DUPLICATES _paths)
  endif()
  if(_own OR _others)
    set_property(
      TARGET ${module} ${_own} APPEND PROPERTY INSTALL_RPATH "${_paths}"
    )
    # The jar is made from files of the build tree.
    set_property(
      TARGET ${module} ${_own} APPEND PROPERTY BUILD_RPATH "${_origin}"
    )
  endif()
endfunction()

# Windows has no rpath: puts ${_own} next to <module> in the build tree.
function(_xsigma_bind_copy_dlls module)
  if(WIN32 AND _own)
    set(_files)
    foreach(_lib IN LISTS _own)
      list(APPEND _files "$<TARGET_FILE:${_lib}>")
    endforeach()
    add_custom_command(
      TARGET ${module}
      POST_BUILD
      COMMAND "${CMAKE_COMMAND}" -E copy_if_different ${_files}
              "$<TARGET_FILE_DIR:${module}>"
      VERBATIM
    )
  endif()
endfunction()

# In addition to the public usage requirements obtained by linking the
# library, compile its bindings with its private definitions and options.
function(_xbind_compile_settings binding)
  if(NOT _scope)
    target_compile_definitions(${binding} PRIVATE "${_def}")
    target_compile_options(${binding} PRIVATE "${_opts}")
    target_include_directories(${binding} PRIVATE "${_inc}")
  endif()
endfunction()

function(xsigma_add_bindings target)
  set(_one
      PREFIX
      NAMESPACE
      PACKAGE
      MODULE
      EXCEL_PREFIX
      VERSION
      EXTENSIONS_DIR
      TEMPLATES_DIR
      LICENSE_HEADER
      CONFIG
      OUTPUT_DIR
  )
  set(_multi LANGUAGES INCLUDE_DIR HEADERS IMPORTS IMPORT_JARS IMPORT_ASSEMBLIES)
  cmake_parse_arguments(XSB "INSTALL" "${_one}" "${_multi}" ${ARGN})
  if(NOT TARGET ${target})
    message(FATAL_ERROR "xsigma_add_bindings: ${target} is not a target")
  endif()
  set(_config_args)
  if(XSB_CONFIG)
    if(NOT Python3_EXECUTABLE)
      find_package(Python3 REQUIRED COMPONENTS Interpreter)
    endif()
    get_filename_component(XSB_CONFIG "${XSB_CONFIG}" ABSOLUTE)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${XSB_CONFIG}")
    _xsigma_bind_command(_config_cmd)
    execute_process(COMMAND ${_config_cmd} config "${XSB_CONFIG}"
                    RESULT_VARIABLE _rc OUTPUT_VARIABLE _json ERROR_VARIABLE _err)
    if(NOT _rc EQUAL 0)
      message(FATAL_ERROR "XBind configuration failed: ${_err}")
    endif()
    foreach(_key prefix namespace package version excel_prefix languages include_dir headers)
      string(TOUPPER "${_key}" _upper)
      if(NOT XSB_${_upper})
        string(JSON XSB_${_upper} GET "${_json}" "${_key}")
      endif()
    endforeach()
    set(_config_args "--config=${XSB_CONFIG}")
  endif()
  if(NOT XSB_PREFIX)
    message(FATAL_ERROR "xsigma_add_bindings(${target}): PREFIX is required")
  endif()
  if(XSB_LICENSE_HEADER)
    get_filename_component(XSB_LICENSE_HEADER "${XSB_LICENSE_HEADER}" ABSOLUTE)
    if(NOT EXISTS "${XSB_LICENSE_HEADER}" OR IS_DIRECTORY "${XSB_LICENSE_HEADER}")
      message(FATAL_ERROR "Invalid LICENSE_HEADER file: ${XSB_LICENSE_HEADER}")
    endif()
  endif()
  if(NOT XSB_MODULE)
    set(XSB_MODULE "${target}")
  endif()
  if(NOT Python3_EXECUTABLE)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
  endif()
  string(TOLOWER "${XSB_MODULE}" _module_lower)
  string(MAKE_C_IDENTIFIER "${_module_lower}" _module_id)
  if(NOT XSB_PACKAGE)
    set(XSB_PACKAGE "${_module_id}")
  endif()
  if(NOT XSB_LANGUAGES)
    set(XSB_LANGUAGES python)
  endif()
  if(NOT XSB_INCLUDE_DIR)
    set(XSB_INCLUDE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/include")
  endif()
  if(NOT XSB_VERSION AND PROJECT_VERSION)
    set(XSB_VERSION "${PROJECT_VERSION}")
  endif()
  if(NOT XSB_EXTENSIONS_DIR
     AND IS_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/bindings/extensions"
  )
    set(XSB_EXTENSIONS_DIR "${CMAKE_CURRENT_SOURCE_DIR}/bindings/extensions")
  endif()
  if(NOT XSB_TEMPLATES_DIR AND IS_DIRECTORY
                               "${CMAKE_CURRENT_SOURCE_DIR}/bindings/templates"
  )
    set(XSB_TEMPLATES_DIR "${CMAKE_CURRENT_SOURCE_DIR}/bindings/templates")
  endif()
  if(NOT XSB_OUTPUT_DIR)
    set(XSB_OUTPUT_DIR "${CMAKE_CURRENT_BINARY_DIR}/xsigma_bind")
  endif()

  set(_headers)
  set(_header_args)
  if(XSB_HEADERS)
    foreach(_h IN LISTS XSB_HEADERS)
      if(NOT IS_ABSOLUTE "${_h}")
        list(GET XSB_INCLUDE_DIR 0 _first)
        set(_h "${_first}/${_h}")
      endif()
      list(APPEND _headers "${_h}")
    endforeach()
    set(_header_args --headers ${_headers})
  else()
    # The generator finds the same headers itself and parses the annotated ones;
    # the list here is for dependency tracking.
    foreach(_dir IN LISTS XSB_INCLUDE_DIR)
      file(
        GLOB_RECURSE
        _found
        CONFIGURE_DEPENDS
        "${_dir}/*.h"
        "${_dir}/*.hpp"
        "${_dir}/*.hh"
        "${_dir}/*.hxx"
      )
      list(APPEND _headers ${_found})
    endforeach()
  endif()
  list(SORT _headers)

  _xsigma_bind_command(_xsb)
  file(
    GLOB_RECURSE
    _generator_sources
    CONFIGURE_DEPENDS
    "${_XSIGMA_BIND_PACKAGE_DIR}/*.py"
    "${_XSIGMA_BIND_PACKAGE_DIR}/*.j2"
    "${_XSIGMA_BIND_PACKAGE_DIR}/backends/*.h"
    "${_XSIGMA_BIND_PACKAGE_DIR}/backends/*.java"
    "${_XSIGMA_BIND_PACKAGE_DIR}/backends/*.cs"
    "${_XSIGMA_BIND_PACKAGE_DIR}/backends/*.cpp"
  )

  set(_include_args)
  foreach(_dir IN LISTS XSB_INCLUDE_DIR)
    list(APPEND _include_args --include-dir "${_dir}")
  endforeach()
  set(_imports)
  set(_import_args)
  foreach(_imp IN LISTS XSB_IMPORTS)
    if(NOT _imp MATCHES "\\.json$")
      _xsigma_bind_package_model("${_imp}" _imp)
    endif()
    list(APPEND _imports "${_imp}")
    list(APPEND _import_args --import "${_imp}")
  endforeach()

  _xsigma_bind_libraries(${target} ${_imports})
  set(_library_args)
  set(_shipped "${_others}")
  foreach(_lib IN LISTS _own)
    list(APPEND _library_args "--library=${_lib}")
    list(APPEND _shipped "${_lib}=${XSB_PACKAGE}")
  endforeach()
  set_property(
    GLOBAL PROPERTY "_XSIGMA_BIND_SHIPPED_${XSB_OUTPUT_DIR}/api.json"
                    "${_shipped}"
  )

  # Same include paths and defines as the real build, for every generator
  # (Ninja, Makefiles, Xcode, Visual Studio). Transitive usage requirements are
  # included.
  set(_flags "${XSB_OUTPUT_DIR}/flags-$<CONFIG>.rsp")
  # INTERFACE and imported libraries are not compiled here, so only their
  # INTERFACE_* properties are set.
  get_target_property(_type ${target} TYPE)
  get_target_property(_imported ${target} IMPORTED)
  set(_scope "")
  if(_type STREQUAL "INTERFACE_LIBRARY" OR _imported)
    set(_scope "INTERFACE_")
  endif()
  set(_inc "$<TARGET_PROPERTY:${target},${_scope}INCLUDE_DIRECTORIES>")
  set(_def "$<TARGET_PROPERTY:${target},${_scope}COMPILE_DEFINITIONS>")
  set(_opts "$<TARGET_PROPERTY:${target},${_scope}COMPILE_OPTIONS>")
  set(_options "${XSB_OUTPUT_DIR}/options-$<CONFIG>.rsp")
  # Global flags are already applied to native targets by CMake. Preserve their
  # order and pass only preprocessing and ABI settings on to libclang.
  set(_global_flags "${CMAKE_CXX_FLAGS}")
  separate_arguments(_global_flags NATIVE_COMMAND "${_global_flags}")
  string(REPLACE ";" "\n" _global_flags "${_global_flags}")
  set(_configs ${CMAKE_CONFIGURATION_TYPES} ${CMAKE_BUILD_TYPE})
  list(REMOVE_DUPLICATES _configs)
  foreach(_cfg IN LISTS _configs)
    string(TOUPPER "${_cfg}" _uc)
    set(_cfg_flags "${CMAKE_CXX_FLAGS_${_uc}}")
    separate_arguments(_cfg_flags NATIVE_COMMAND "${_cfg_flags}")
    string(REPLACE ";" "\n" _cfg_flags "${_cfg_flags}")
    string(APPEND _global_flags "$<$<CONFIG:${_cfg}>:\n${_cfg_flags}>")
  endforeach()
  if(CMAKE_CXX_COMPILER_TARGET)
    string(APPEND _global_flags "\n--target=${CMAKE_CXX_COMPILER_TARGET}")
  endif()
  if(CMAKE_SYSROOT)
    string(APPEND _global_flags "\n--sysroot=${CMAKE_SYSROOT}")
  endif()
  if(APPLE AND CMAKE_OSX_ARCHITECTURES AND NOT CMAKE_OSX_ARCHITECTURES MATCHES ";")
    string(APPEND _global_flags "\n-arch\n${CMAKE_OSX_ARCHITECTURES}")
  endif()
  file(GENERATE OUTPUT "${_flags}"
       CONTENT "$<$<BOOL:${_inc}>:-I$<JOIN:${_inc},\n-I>\n>$<$<BOOL:${_def}>:-D$<JOIN:${_def},\n-D>\n>"
       CONDITION "$<COMPILE_LANGUAGE:CXX>")
  file(GENERATE OUTPUT "${_options}"
       CONTENT "${_global_flags}\n$<JOIN:${_opts},\n>\n"
       CONDITION "$<COMPILE_LANGUAGE:CXX>")
  get_target_property(_std ${target} CXX_STANDARD)
  if(NOT _std)
    set(_std 20)
  endif()

  # The parse must see the sizes of the build (size_t, _WIN64), not those of
  # libclang, which is usually 64-bit.
  set(_target_args "")
  if(WIN32 AND CMAKE_SIZEOF_VOID_P EQUAL 4)
    set(_target_args "--flags-file=${XSB_OUTPUT_DIR}/flags-x86.rsp")
    file(WRITE "${XSB_OUTPUT_DIR}/flags-x86.rsp"
         "--target=i686-pc-windows-msvc\n"
    )
  endif()

  set(_api_json "${XSB_OUTPUT_DIR}/api.json")
  string(REPLACE ";" "," _langs_csv "${XSB_LANGUAGES}")
  add_custom_command(
    OUTPUT "${_api_json}"
    # "--opt=value" keeps empty values (VERBATIM drops empty separate
    # arguments).
    COMMAND
      ${_xsb} parse ${_config_args} "--module=${XSB_MODULE}" "--prefix=${XSB_PREFIX}"
      "--namespace=${XSB_NAMESPACE}" "--package=${XSB_PACKAGE}"
      "--excel-prefix=${XSB_EXCEL_PREFIX}" "--version=${XSB_VERSION}"
      ${_include_args} ${_header_args} "--flags-file=${_flags}" "--cmake-options=${_options}" ${_target_args}
      "--std=c++${_std}" ${_import_args} ${_library_args}
      "--languages=${_langs_csv}" "--out=${_api_json}"
    DEPENDS ${XSB_CONFIG} ${_headers} ${_generator_sources} ${_imports} "${_flags}" "${_options}"
    COMMENT "XBind: parsing ${XSB_MODULE} headers"
    VERBATIM COMMAND_EXPAND_LISTS
  )
  add_custom_target(${target}_bindings_model DEPENDS "${_api_json}")
  set(${target}_API_JSON "${_api_json}" PARENT_SCOPE)

  # One package directory per configuration, so a Debug build never replaces
  # Release.
  set(_python_dir "${XSB_OUTPUT_DIR}/python")
  set(_capi_dir "${XSB_OUTPUT_DIR}/capi")
  set(_java_dir "${XSB_OUTPUT_DIR}/java")
  set(_csharp_dir "${XSB_OUTPUT_DIR}/csharp")
  set(_excel_dir "${XSB_OUTPUT_DIR}/excel")
  get_property(_multi_config GLOBAL PROPERTY GENERATOR_IS_MULTI_CONFIG)
  if(_multi_config)
    string(APPEND _python_dir "/$<CONFIG>")
    string(APPEND _capi_dir "/$<CONFIG>")
    string(APPEND _java_dir "/$<CONFIG>")
    string(APPEND _csharp_dir "/$<CONFIG>")
    string(APPEND _excel_dir "/$<CONFIG>")
  endif()

  foreach(_lang IN LISTS XSB_LANGUAGES)
    if(_lang STREQUAL "python")
      _xsigma_bind_python(${target})
      set(${target}_PYTHON_DIR "${_python_dir}" PARENT_SCOPE)
      # For xsigma_add_binding_tests: every package of this build.
      set_property(GLOBAL APPEND PROPERTY XSIGMA_BIND_PYTHON_DIRS "${_python_dir}")
    elseif(_lang STREQUAL "capi")
      if(NOT TARGET ${target}_capi)
        _xsigma_bind_capi(${target})
      endif()
      set(${target}_CAPI_DIR "${_capi_dir}" PARENT_SCOPE)
    elseif(_lang STREQUAL "java")
      _xsigma_bind_java(${target})
      set(${target}_JAR "${_jar}" PARENT_SCOPE)
      set_property(GLOBAL PROPERTY XSIGMA_BIND_${target}_CLASSPATH "${_jar}"
                                                                   ${XSB_IMPORT_JARS}
      )
      set(${target}_CAPI_DIR "${_capi_dir}" PARENT_SCOPE)
    elseif(_lang STREQUAL "csharp")
      _xsigma_bind_csharp(${target})
      set(${target}_ASSEMBLY "${_assembly}" PARENT_SCOPE)
      set(${target}_CSHARP_DIR "${_csharp_dir}" PARENT_SCOPE)
      set_property(
        GLOBAL PROPERTY XSIGMA_BIND_${target}_ASSEMBLIES "${_assembly}"
                                                         ${XSB_IMPORT_ASSEMBLIES}
      )
      # The folders of the assemblies this one imports hold their native libraries too.
      set(_cs_dirs "${_csharp_dir}")
      foreach(_dll IN LISTS XSB_IMPORT_ASSEMBLIES)
        get_filename_component(_dll_dir "${_dll}" DIRECTORY)
        list(APPEND _cs_dirs "${_dll_dir}")
      endforeach()
      set_property(GLOBAL PROPERTY XSIGMA_BIND_${target}_CSHARP_DIRS ${_cs_dirs})
      set(${target}_CAPI_DIR "${_capi_dir}" PARENT_SCOPE)
    elseif(_lang STREQUAL "excel")
      _xsigma_bind_excel(${target})
      set(${target}_XLL "${_excel_dir}/${_module_id}.xll" PARENT_SCOPE)
    else()
      message(
        FATAL_ERROR
          "xsigma_add_bindings(${target}): unknown language '${_lang}'"
      )
    endif()
  endforeach()

  message("  Bindings module     : ${XSB_MODULE} -> ${XSB_PACKAGE}")
  message("  Binding languages   : ${XSB_LANGUAGES}")
endfunction()

# Adds the command that generates one language into ${_out}; sets _sources (its
# .cpp files).
macro(_xsigma_bind_generate _language _out)
  set(_ext_args)
  set(_ext_files)
  if(XSB_EXTENSIONS_DIR)
    set(_ext_args --extensions "${XSB_EXTENSIONS_DIR}")
    file(GLOB _ext_files CONFIGURE_DEPENDS
         "${XSB_EXTENSIONS_DIR}/${_language}/*"
    )
  endif()
  execute_process(
    COMMAND
      ${_xsb} outputs --lang ${_language} --module "${XSB_MODULE}" --package
      "${XSB_PACKAGE}" ${_include_args} ${_header_args} ${_ext_args}
    OUTPUT_VARIABLE _rel_outputs
    RESULT_VARIABLE _rc
    ERROR_VARIABLE _err
    OUTPUT_STRIP_TRAILING_WHITESPACE
  )
  if(NOT _rc EQUAL 0)
    message(
      FATAL_ERROR "XBind: listing ${_language} outputs failed:\n${_err}"
    )
  endif()
  string(REPLACE "\n" ";" _rel_outputs "${_rel_outputs}")
  set(_outputs)
  set(_sources)
  foreach(_rel IN LISTS _rel_outputs)
    list(APPEND _outputs "${_out}/${_rel}")
    if(_rel MATCHES "\\.cpp$")
      list(APPEND _sources "${_out}/${_rel}")
    endif()
  endforeach()
  set(_tmpl_args)
  if(XSB_TEMPLATES_DIR)
    set(_tmpl_args --templates "${XSB_TEMPLATES_DIR}")
  endif()
  if(XSB_LICENSE_HEADER)
    list(APPEND _tmpl_args --license-header "${XSB_LICENSE_HEADER}")
    list(APPEND _ext_files "${XSB_LICENSE_HEADER}")
  endif()
  add_custom_command(
    OUTPUT ${_outputs}
    COMMAND ${_xsb} generate --model "${_api_json}" --lang ${_language} --out
            "${_out}" ${_import_args} ${_ext_args} ${_tmpl_args}
    # Generated modules embed imported API hashes even when their own model is unchanged.
    DEPENDS "${_api_json}" ${_imports} ${_ext_files} ${_generator_sources}
    COMMENT "XBind: generating ${_language} bindings for ${XSB_MODULE}"
    VERBATIM COMMAND_EXPAND_LISTS
  )
endmacro()

# C ABI: one shared library ${target}_capi and its C headers.
macro(_xsigma_bind_capi target)
  set(_capi_out "${XSB_OUTPUT_DIR}/c")
  _xsigma_bind_generate(capi "${_capi_out}")
  add_library(${target}_capi SHARED ${_sources})
  set_target_properties(
    ${target}_capi
    PROPERTIES OUTPUT_NAME "${_module_id}_capi"
               LIBRARY_OUTPUT_DIRECTORY "$<1:${_capi_dir}>"
               RUNTIME_OUTPUT_DIRECTORY "$<1:${_capi_dir}>"
               CXX_VISIBILITY_PRESET hidden
               VISIBILITY_INLINES_HIDDEN ON
  )
  target_compile_features(${target}_capi PRIVATE cxx_std_${_std})
  target_include_directories(
    ${target}_capi PRIVATE "${_capi_out}/cpp" ${XSB_INCLUDE_DIR}
    PUBLIC "$<BUILD_INTERFACE:${_capi_out}/include>"
  )
  target_link_libraries(${target}_capi PRIVATE ${target})
  _xbind_compile_settings(${target}_capi)
  _xsigma_bind_rpath(${target}_capi "")
  _xsigma_bind_copy_dlls(${target}_capi)
  if(XSB_INSTALL)
    if(_own)
      install(
        TARGETS ${_own}
        COMPONENT capi
        LIBRARY DESTINATION lib NAMELINK_SKIP
        RUNTIME DESTINATION bin
      )
    endif()
    install(
      TARGETS ${target}_capi
      COMPONENT capi
      LIBRARY DESTINATION lib
      RUNTIME DESTINATION bin
      ARCHIVE DESTINATION lib
    )
    install(DIRECTORY "${_capi_out}/include/" DESTINATION include
            COMPONENT capi
    )
    install(
      FILES "${_api_json}"
      DESTINATION include
      COMPONENT capi
      RENAME "${_module_id}.api.json"
    )
  endif()
endmacro()

# Java: ${_java_dir}/<module>.jar with the classes and the C ABI library.
macro(_xsigma_bind_java target)
  find_package(Java 21 REQUIRED COMPONENTS Development)
  if(NOT TARGET ${target}_capi)
    _xsigma_bind_capi(${target})
  endif()
  # java.lang.foreign is final since 22. In 21 it is a preview feature, and the
  # jar then runs on Java 21 only.
  set(_java_args --release 22)
  if(Java_VERSION_MAJOR EQUAL 21)
    set(_java_args --release 21 --enable-preview)
  endif()
  set(_java_out "${XSB_OUTPUT_DIR}/j")
  _xsigma_bind_generate(java "${_java_out}")
  set(_java_extensions)
  if(XSB_EXTENSIONS_DIR)
    file(GLOB _java_extensions CONFIGURE_DEPENDS
         "${XSB_EXTENSIONS_DIR}/java/*.java"
    )
  endif()
  # The class path goes in an argument file: on Windows it holds ";", which
  # COMMAND_EXPAND_LISTS would split into several arguments.
  set(_classpath)
  if(XSB_IMPORT_JARS)
    if(CMAKE_HOST_WIN32)
      set(_cp "${XSB_IMPORT_JARS}")
    else()
      string(REPLACE ";" ":" _cp "${XSB_IMPORT_JARS}")
    endif()
    set(_cp_file "${XSB_OUTPUT_DIR}/native-$<CONFIG>/${_module_id}_classpath.txt")
    file(GENERATE OUTPUT "${_cp_file}" CONTENT "-cp\n\"${_cp}\"\n")
    set(_classpath "@${_cp_file}")
  endif()
  # Same names as Library.platform() in the Java runtime.
  set(_arch "${CMAKE_SYSTEM_PROCESSOR}")
  if(APPLE AND CMAKE_OSX_ARCHITECTURES)
    set(_arch "${CMAKE_OSX_ARCHITECTURES}")
  endif()
  string(TOLOWER "${_arch}" _arch)
  string(REGEX REPLACE "^(aarch64|arm64)$" "arm64" _arch "${_arch}")
  string(REGEX REPLACE "^(amd64|x86_64)$" "x86_64" _arch "${_arch}")
  set(_platform
      "$<IF:$<PLATFORM_ID:Darwin>,macos,$<IF:$<PLATFORM_ID:Windows>,windows,linux>>"
  )
  set(_classes "${_java_dir}/classes")
  set(_jar "${_java_dir}/${_module_id}.jar")
  file(
    WRITE "${XSB_OUTPUT_DIR}/manifest.txt"
    "Enable-Native-Access: ALL-UNNAMED\nImplementation-Version: ${XSB_VERSION}\n"
  )
  # The shared libraries the C ABI library needs, in the order to load them.
  set(_native "$<TARGET_FILE:${target}_capi>")
  set(_names)
  foreach(_lib IN LISTS _own)
    if(WIN32)
      list(APPEND _native "$<TARGET_FILE:${_lib}>")
      string(APPEND _names "$<TARGET_FILE_NAME:${_lib}>\n")
    else() # under the name that the dynamic linker looks for
      list(APPEND _native "$<TARGET_SONAME_FILE:${_lib}>")
      string(APPEND _names "$<TARGET_SONAME_FILE_NAME:${_lib}>\n")
    endif()
  endforeach()
  set(_list "${XSB_OUTPUT_DIR}/native-$<CONFIG>/${_module_id}_capi.libraries")
  file(GENERATE OUTPUT "${_list}" CONTENT "${_names}")
  list(APPEND _native "${_list}")
  add_custom_command(
    OUTPUT "${_jar}"
    COMMAND "${CMAKE_COMMAND}" -E rm -rf "${_classes}"
    COMMAND
      "${Java_JAVAC_EXECUTABLE}" ${_java_args} -encoding UTF-8
      -Xlint:-options,-preview ${_classpath} -d "${_classes}" @sources.txt
      ${_java_extensions}
    COMMAND "${CMAKE_COMMAND}" -E make_directory
            "${_classes}/native/${_platform}-${_arch}"
    COMMAND "${CMAKE_COMMAND}" -E copy ${_native}
            "${_classes}/native/${_platform}-${_arch}/"
    COMMAND "${Java_JAR_EXECUTABLE}" --create --file "${_jar}" --manifest
            "${XSB_OUTPUT_DIR}/manifest.txt" -C "${_classes}" .
    DEPENDS ${_outputs} ${_java_extensions} ${XSB_IMPORT_JARS} ${target}_capi
            ${_own}
    WORKING_DIRECTORY "${_java_out}"
    COMMENT "XBind: building the Java archive of ${XSB_MODULE}"
    VERBATIM COMMAND_EXPAND_LISTS
  )
  add_custom_target(${target}_java ALL DEPENDS "${_jar}")
  if(XSB_INSTALL)
    install(FILES "${_jar}" DESTINATION java COMPONENT java)
    install(
      FILES "${_api_json}"
      DESTINATION java
      COMPONENT java
      RENAME "${_module_id}.api.json"
    )
  endif()
endmacro()

# Finds a C# compiler (Roslyn, C# 9 or later) and the .NET 8 or later assemblies to compile
# against. Sets, in the cache so that it happens once per build folder:
#   XSIGMA_BIND_DOTNET           the dotnet host (runs the tests)
#   XSIGMA_BIND_CSC              the compiler command (a list)
#   XSIGMA_BIND_CSHARP_REFS      a response file with one -r: line for each assembly
#   XSIGMA_BIND_CSHARP_TFM       net8.0, net9.0, ...: the framework of the assemblies above
# Set XSIGMA_BIND_CSC yourself (a csc executable) to use another compiler.
function(_xsigma_bind_find_csharp)
  if(XSIGMA_BIND_CSHARP_REFS AND EXISTS "${XSIGMA_BIND_CSHARP_REFS}")
    return()
  endif()
  find_program(
    XSIGMA_BIND_DOTNET
    NAMES dotnet
    HINTS "$ENV{DOTNET_ROOT}" "$ENV{ProgramFiles}/dotnet" "$ENV{HOME}/.dotnet"
          /usr/share/dotnet /usr/lib/dotnet /usr/local/share/dotnet
          /opt/homebrew/opt/dotnet/libexec
  )
  if(NOT XSIGMA_BIND_DOTNET)
    message(
      FATAL_ERROR
        "XBind: the C# binding needs .NET 8 or later, but no dotnet was "
        "found; install it or set DOTNET_ROOT"
    )
  endif()
  get_filename_component(_real "${XSIGMA_BIND_DOTNET}" REALPATH)
  get_filename_component(_root "${_real}" DIRECTORY)

  # The newest runtime of version 8 or later.
  file(GLOB _runtimes LIST_DIRECTORIES true
       "${_root}/shared/Microsoft.NETCore.App/*"
  )
  list(SORT _runtimes COMPARE NATURAL ORDER DESCENDING)
  set(_runtime)
  foreach(_dir IN LISTS _runtimes)
    get_filename_component(_version "${_dir}" NAME)
    if(_version MATCHES "^([0-9]+)\\.")
      set(_found_major "${CMAKE_MATCH_1}")
      if(_found_major GREATER_EQUAL 8 AND NOT _runtime)
        set(_runtime "${_dir}")
        set(_major "${_found_major}")
      endif()
    endif()
  endforeach()
  if(NOT _runtime)
    message(
      FATAL_ERROR
        "XBind: the C# binding needs the .NET 8 or later runtime, and "
        "${_root}/shared/Microsoft.NETCore.App has none"
    )
  endif()

  # The reference assemblies of the SDK, else the runtime's own assemblies.
  file(GLOB _packs LIST_DIRECTORIES true
       "${_root}/packs/Microsoft.NETCore.App.Ref/${_major}.*/ref/net${_major}.0"
  )
  list(SORT _packs COMPARE NATURAL ORDER DESCENDING)
  set(_refs)
  if(_packs)
    list(GET _packs 0 _pack)
    file(GLOB _refs "${_pack}/*.dll")
  else()
    file(GLOB _refs "${_runtime}/System*.dll" "${_runtime}/netstandard.dll"
         "${_runtime}/mscorlib.dll" "${_runtime}/Microsoft.CSharp.dll"
    )
    list(FILTER _refs EXCLUDE REGEX "Native")
  endif()
  set(_text)
  foreach(_ref IN LISTS _refs)
    string(APPEND _text "-r:\"${_ref}\"\n")
  endforeach()
  file(WRITE "${CMAKE_BINARY_DIR}/xsigma_bind_csharp_references.rsp" "${_text}")

  # The compiler: the SDK's, else a Roslyn csc (Visual Studio, Mono).
  if(NOT XSIGMA_BIND_CSC)
    file(GLOB _sdk_csc "${_root}/sdk/*/Roslyn/bincore/csc.dll")
    list(SORT _sdk_csc COMPARE NATURAL ORDER DESCENDING)
    if(_sdk_csc)
      list(GET _sdk_csc 0 _csc)
      set(_command "${XSIGMA_BIND_DOTNET}" "${_csc}")
    else()
      find_program(
        _xsb_csc
        NAMES csc csc.exe
        HINTS "$ENV{VSINSTALLDIR}/MSBuild/Current/Bin/Roslyn"
              "$ENV{VSINSTALLDIR}/MSBuild/15.0/Bin/Roslyn"
      )
      if(NOT _xsb_csc)
        message(
          FATAL_ERROR
            "XBind: the C# binding needs a Roslyn C# compiler: install "
            "the .NET SDK, or set XSIGMA_BIND_CSC to a csc executable"
        )
      endif()
      set(_command "${_xsb_csc}")
    endif()
  else()
    set(_command ${XSIGMA_BIND_CSC})
  endif()
  # The compilers of .NET Framework answer -version with an error.
  execute_process(
    COMMAND ${_command} -version OUTPUT_VARIABLE _csc_version
    RESULT_VARIABLE _rc ERROR_QUIET OUTPUT_STRIP_TRAILING_WHITESPACE
  )
  if(NOT _rc EQUAL 0 OR NOT _csc_version MATCHES "^[4-9]\\.|^[1-9][0-9]\\.")
    message(
      FATAL_ERROR
        "XBind: ${_command} is not a Roslyn C# compiler of version 4 or "
        "later (it said: '${_csc_version}'); the C# binding needs C# 9"
    )
  endif()
  set(XSIGMA_BIND_CSC "${_command}" CACHE STRING "C# compiler command" FORCE)
  set(XSIGMA_BIND_CSHARP_TFM "net${_major}.0" CACHE INTERNAL "")
  set(XSIGMA_BIND_CSHARP_REFS
      "${CMAKE_BINARY_DIR}/xsigma_bind_csharp_references.rsp"
      CACHE INTERNAL ""
  )
  message("  C# compiler         : ${_command} (${_csc_version}), ${_runtime}")
endfunction()

# C#: ${_csharp_dir}/<module>.dll (<module>_net.dll if a native library of the module has that name on Windows) with the classes, next to the C ABI library and the shared
# libraries it needs.
macro(_xsigma_bind_csharp target)
  _xsigma_bind_find_csharp()
  if(NOT TARGET ${target}_capi)
    _xsigma_bind_capi(${target})
  endif()
  set(_cs_out "${XSB_OUTPUT_DIR}/cs")
  _xsigma_bind_generate(csharp "${_cs_out}")
  set(_cs_extensions)
  if(XSB_EXTENSIONS_DIR)
    file(GLOB _cs_extensions CONFIGURE_DEPENDS
         "${XSB_EXTENSIONS_DIR}/csharp/*.cs"
    )
  endif()
  # The assemblies of the imported modules, in a response file: their paths may hold
  # generator expressions.
  set(_cs_imports)
  set(_cs_import_args)
  if(XSB_IMPORT_ASSEMBLIES)
    set(_cs_text)
    foreach(_dll IN LISTS XSB_IMPORT_ASSEMBLIES)
      string(APPEND _cs_text "-r:\"${_dll}\"\n")
    endforeach()
    set(_cs_import_file
        "${XSB_OUTPUT_DIR}/native-csharp-$<CONFIG>/${_module_id}_assemblies.rsp"
    )
    file(GENERATE OUTPUT "${_cs_import_file}" CONTENT "${_cs_text}")
    set(_cs_import_args "@${_cs_import_file}")
  endif()
  # The native libraries are copied next to the assembly. On Windows a library of the same
  # name (DateTime.dll beside datetime.dll) would replace it, so the assembly is then
  # called <module>_net.dll.
  set(_assembly_id "${_module_id}")
  if(WIN32)
    foreach(_lib IN LISTS _own)
      get_target_property(_lib_name ${_lib} OUTPUT_NAME)
      if(NOT _lib_name)
        set(_lib_name "${_lib}")
      endif()
      string(TOLOWER "${_lib_name}" _lib_name)
      if(_lib_name STREQUAL "${_module_id}")
        set(_assembly_id "${_module_id}_net")
      endif()
    endforeach()
  endif()
  set(_assembly "${_csharp_dir}/${_assembly_id}.dll")
  # The shared libraries the C ABI library needs, in the order to load them.
  set(_native "$<TARGET_FILE:${target}_capi>")
  set(_names)
  foreach(_lib IN LISTS _own)
    if(WIN32)
      list(APPEND _native "$<TARGET_FILE:${_lib}>")
      string(APPEND _names "$<TARGET_FILE_NAME:${_lib}>\n")
    else() # under the name that the dynamic linker looks for
      list(APPEND _native "$<TARGET_SONAME_FILE:${_lib}>")
      string(APPEND _names "$<TARGET_SONAME_FILE_NAME:${_lib}>\n")
    endif()
  endforeach()
  set(_list "${XSB_OUTPUT_DIR}/native-csharp-$<CONFIG>/${_module_id}_capi.libraries")
  file(GENERATE OUTPUT "${_list}" CONTENT "${_names}")
  list(APPEND _native "${_list}")
  add_custom_command(
    OUTPUT "${_assembly}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${_csharp_dir}"
    COMMAND
      ${XSIGMA_BIND_CSC} -nologo -noconfig -nostdlib -unsafe -nullable:enable
      -langversion:latest -optimize+ -debug:portable
      "@${XSIGMA_BIND_CSHARP_REFS}" ${_cs_import_args} -target:library
      "-out:${_assembly}" @sources.txt ${_cs_extensions}
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different ${_native}
            "${_csharp_dir}/"
    DEPENDS ${_outputs} ${_cs_extensions} ${XSB_IMPORT_ASSEMBLIES}
            ${target}_capi ${_own}
    WORKING_DIRECTORY "${_cs_out}"
    COMMENT "XBind: building the C# assembly of ${XSB_MODULE}"
    VERBATIM COMMAND_EXPAND_LISTS
  )
  add_custom_target(${target}_csharp ALL DEPENDS "${_assembly}")
  if(XSB_INSTALL)
    install(DIRECTORY "${_csharp_dir}/" DESTINATION csharp COMPONENT csharp
            FILES_MATCHING PATTERN "*.dll" PATTERN "*.so*" PATTERN "*.dylib"
                           PATTERN "*.libraries"
    )
    install(
      FILES "${_api_json}"
      DESTINATION csharp
      COMPONENT csharp
      RENAME "${_module_id}.api.json"
    )
  endif()
endmacro()

# Excel: the add-in ${_excel_dir}/<module>.xll. Other systems than Windows can
# build and test it, but only Excel for Windows loads it.
macro(_xsigma_bind_excel target)
  if(WIN32 AND CMAKE_SIZEOF_VOID_P EQUAL 4 AND NOT MSVC)
    message(
      FATAL_ERROR
        "xsigma_add_bindings(${target}): a 32-bit Excel add-in needs MSVC or "
        "clang-cl"
    )
  endif()
  set(_excel_out "${XSB_OUTPUT_DIR}/xl")
  _xsigma_bind_generate(excel "${_excel_out}")
  add_library(${target}_excel MODULE ${_sources})
  set_target_properties(
    ${target}_excel
    PROPERTIES OUTPUT_NAME "${_module_id}"
               PREFIX ""
               SUFFIX ".xll"
               LIBRARY_OUTPUT_DIRECTORY "$<1:${_excel_dir}>"
               # Windows writes <name>.lib next to the target: not where a
               # static library of that name is.
               ARCHIVE_OUTPUT_DIRECTORY "$<1:${_excel_dir}>"
               CXX_VISIBILITY_PRESET hidden
               VISIBILITY_INLINES_HIDDEN ON
  )
  target_compile_features(${target}_excel PRIVATE cxx_std_${_std})
  target_compile_options(
    ${target}_excel PRIVATE $<$<CXX_COMPILER_ID:MSVC>:/utf-8>
  )
  target_include_directories(
    ${target}_excel PRIVATE "${_excel_out}/cpp" ${XSB_INCLUDE_DIR}
  )
  target_link_libraries(${target}_excel PRIVATE ${target})
  _xbind_compile_settings(${target}_excel)
  if(XSB_INSTALL)
    if(_own OR _others)
      message(
        FATAL_ERROR
          "xsigma_add_bindings(${target}): an Excel add-in is a single file, so "
          "it needs static libraries, but ${_own}${_others} is shared; configure "
          "a build for excel alone with BUILD_SHARED_LIBS=OFF"
      )
    endif()
    # The 32-bit add-in has the same name: installed beside the 64-bit one.
    set(_excel_install excel)
    if(WIN32 AND CMAKE_SIZEOF_VOID_P EQUAL 4)
      set(_excel_install excel/x86)
    endif()
    install(TARGETS ${target}_excel LIBRARY DESTINATION ${_excel_install}
                                            COMPONENT excel
    )
  endif()
endmacro()

# Python backend: generated sources -> pybind11 module in
# ${_python_dir}/<package>.
macro(_xsigma_bind_python target)
  if(NOT TARGET pybind11::module)
    if(NOT pybind11_DIR)
      execute_process(
        COMMAND "${Python3_EXECUTABLE}" -m pybind11 --cmakedir
        OUTPUT_VARIABLE _pybind11_dir
        OUTPUT_STRIP_TRAILING_WHITESPACE
        RESULT_VARIABLE _pybind11_rc
        ERROR_QUIET
      )
      if(_pybind11_rc EQUAL 0)
        set(pybind11_DIR "${_pybind11_dir}")
      endif()
    endif()
    find_package(Python3 REQUIRED COMPONENTS Interpreter Development.Module)
    set(PYBIND11_FINDPYTHON ON)
    find_package(pybind11 3.0 CONFIG REQUIRED)
  endif()

  set(_py_out "${XSB_OUTPUT_DIR}/py")
  _xsigma_bind_generate(python "${_py_out}")
  set(_ext_cpp)
  if(XSB_EXTENSIONS_DIR)
    file(GLOB _ext_cpp CONFIGURE_DEPENDS "${XSB_EXTENSIONS_DIR}/python/*.cpp")
  endif()

  string(REPLACE "." "/" _pkg_path "${XSB_PACKAGE}")
  set(_pkg_dir "${_python_dir}/${_pkg_path}")
  pybind11_add_module(${target}_python MODULE ${_sources} ${_ext_cpp})
  set_target_properties(
    ${target}_python
    PROPERTIES OUTPUT_NAME "_${_module_id}" LIBRARY_OUTPUT_DIRECTORY
                                            "$<1:${_pkg_dir}>"
               CXX_VISIBILITY_PRESET hidden
  )
  target_compile_features(${target}_python PRIVATE cxx_std_${_std})
  target_include_directories(
    ${target}_python PRIVATE "${_py_out}/cpp" ${XSB_INCLUDE_DIR}
  )
  target_link_libraries(${target}_python PRIVATE ${target})
  _xbind_compile_settings(${target}_python)
  string(REGEX REPLACE "[^/]+" ".." _to_site "${_pkg_path}")
  _xsigma_bind_rpath(${target}_python "${_to_site}")
  _xsigma_bind_copy_dlls(${target}_python)
  # Copy the pure-Python package files next to the extension module.
  add_custom_command(
    TARGET ${target}_python
    POST_BUILD
    COMMAND "${CMAKE_COMMAND}" -E copy_directory "${_py_out}/python"
            "${_python_dir}"
    VERBATIM
  )
  if(XSB_INSTALL)
    if(_own)
      install(
        TARGETS ${_own}
        COMPONENT python
        LIBRARY DESTINATION "${_pkg_path}" NAMELINK_SKIP
        RUNTIME DESTINATION "${_pkg_path}"
      )
    endif()
    install(TARGETS ${target}_python LIBRARY DESTINATION "${_pkg_path}"
                                             COMPONENT python
    )
    install(DIRECTORY "${_py_out}/python/${_pkg_path}/"
            DESTINATION "${_pkg_path}" COMPONENT python
    )
    # Packages that use this library's types import its model.
    install(FILES "${_api_json}" DESTINATION "${_pkg_path}" COMPONENT python)
  endif()
endmacro()

function(xsigma_add_python_interpreter name)
  if(NOT ARGN)
    message(
      FATAL_ERROR "xsigma_add_python_interpreter(${name}): no targets given"
    )
  endif()
  set(_dirs)
  foreach(_target IN LISTS ARGN)
    if(NOT TARGET ${_target}_python OR NOT ${_target}_PYTHON_DIR)
      message(
        FATAL_ERROR
          "xsigma_add_python_interpreter(${name}): ${_target} has no Python "
          "bindings here; call xsigma_add_bindings(${_target} ...) first"
      )
    endif()
    list(APPEND _dirs "${${_target}_PYTHON_DIR}")
  endforeach()

  # Separate from the modules' requirements: the Pythons that wheels are built
  # with have no libpython. A static one lacks symbols that other extension
  # modules need.
  find_package(
    Python3 QUIET COMPONENTS Interpreter Development.Module Development.Embed
  )
  if(NOT TARGET Python3::Python OR "${Python3_LIBRARIES}" MATCHES "\\.a(;|$)")
    message(
      WARNING
        "xsigma_add_python_interpreter(${name}): not added, because "
        "${Python3_EXECUTABLE} has no shared libpython (Debian and Ubuntu: install "
        "python3-dev; pyenv: build with PYTHON_CONFIGURE_OPTS=--enable-shared)"
    )
    return()
  endif()

  set(_wide "")
  set(_char "char")
  set(_separator ":")
  set(_python "${Python3_EXECUTABLE}")
  if(WIN32)
    # Python takes a program name without a backslash for a bare name: it would
    # look next to ${name} instead, and find no installed packages.
    string(REPLACE "/" "\\" _python "${_python}")
    set(_wide "L")
    set(_char "wchar_t")
    set(_separator "$<SEMICOLON>")
  endif()
  set(_generated "${CMAKE_CURRENT_BINARY_DIR}/${name}_interpreter/$<CONFIG>")
  list(JOIN _dirs "${_separator}" _dirs)
  set(_home "")
  if(WIN32)
    # Windows looks for the standard library next to python3xx.dll, which is
    # copied next to ${name}: without the home, sys.prefix is the build tree and
    # the site-packages of the installation are not found. A virtual environment
    # is still found from the program name.
    execute_process(
      COMMAND "${Python3_EXECUTABLE}" -c "import sys; print(sys.base_prefix)"
      OUTPUT_VARIABLE _base_prefix OUTPUT_STRIP_TRAILING_WHITESPACE
                                   COMMAND_ERROR_IS_FATAL ANY
    )
    set(_home
        "static const wchar_t* const xsb_home = LR\"xsb(${_base_prefix})xsb\";\n"
    )
  endif()
  file(
    GENERATE
    OUTPUT "${_generated}/interpreter_paths.h"
    CONTENT
      "// Generated by XsigmaBind. Do not edit.
#pragma once
static const ${_char}* const xsb_python = ${_wide}R\"xsb(${_python})xsb\";
static const ${_char}* const xsb_modules = ${_wide}R\"xsb(${_dirs})xsb\";
${_home}"
  )

  add_executable(
    ${name}
    "${_XSIGMA_BIND_PACKAGE_DIR}/backends/python/runtime/interpreter.cpp"
  )
  set_target_properties(${name} PROPERTIES ENABLE_EXPORTS ON) # python_stack()
  target_compile_features(${name} PRIVATE cxx_std_17)
  target_compile_options(${name} PRIVATE $<$<CXX_COMPILER_ID:MSVC>:/utf-8>)
  target_include_directories(${name} PRIVATE "${_generated}")
  target_link_libraries(${name} PRIVATE pybind11::pybind11 Python3::Python)
  foreach(_target IN LISTS ARGN)
    add_dependencies(${name} ${_target}_python)
  endforeach()
  if(WIN32)
    # The C runtime of python3xx.dll in every configuration: with the debug one
    # here, that runtime does not know it is in a console program, so
    # redirecting stdin, stdout or stderr leaves the Win32 handles behind and
    # subprocess fails with "invalid handle".
    set_target_properties(
      ${name} PROPERTIES MSVC_RUNTIME_LIBRARY MultiThreadedDLL
    )
    # python3xx.dll is rarely on PATH; python3.dll is for modules that use the
    # stable ABI.
    get_filename_component(
      _dll_dir "${Python3_RUNTIME_LIBRARY_RELEASE}" DIRECTORY
    )
    set(_dlls "$<TARGET_FILE:Python3::Python>")
    if(EXISTS "${_dll_dir}/python3.dll")
      list(APPEND _dlls "${_dll_dir}/python3.dll")
    endif()
    add_custom_command(
      TARGET ${name}
      POST_BUILD
      COMMAND "${CMAKE_COMMAND}" -E copy_if_different ${_dlls}
              "$<TARGET_FILE_DIR:${name}>"
      VERBATIM
    )
  endif()
  message("  Python interpreter  : ${name}")
endfunction()

# xsigma_add_binding_tests(<target> [DIRECTORY <dir>])
#
# Adds the tests of the bindings of <target> to ctest, so that they run with the
# C++ tests: one test per file found in <dir> (default:
# ${CMAKE_CURRENT_SOURCE_DIR}/Testing) for each language built. Call it after
# xsigma_add_bindings, in the same directory. Labels: bindings, and the language.
#
#   <dir>/Python/test_*.py         pytest <dir>/Python: <target>.bindings.python.
#                                  PYTHONPATH holds every package of this build;
#                                  XSIGMA_BIND_TESTING=1 (a module that does not
#                                  import must fail the test, not skip it).
#   <dir>/Java/*.java              compiled with the build, against the jars;
#                                  each <Name>Check.java runs as
#                                  <target>.bindings.java.<Name>Check.
#   <dir>/CSharp/*.cs              compiled with the build, against the assemblies;
#                                  each <Name>Check.cs runs (dotnet) as
#                                  <target>.bindings.csharp.<Name>Check.
#   <dir>/Excel/check_*.py         python <script> <add-in> <folder of its DLLs>
#                                  on the mock Excel host, whose folder is in
#                                  XSIGMA_BIND_MOCK_EXCEL_DIR (every platform
#                                  that builds the add-in):
#                                  <target>.bindings.excel.<script>.
#   <dir>/Excel/spreadsheets/*.xlsx  each workbook's "Tests" sheet in the
#                                  installed Excel: <target>.bindings.excel_app.
#                                  Windows, 64-bit, static <target>, and
#                                  XSIGMA_BIND_TEST_EXCEL_APP (default ON).
#
# The mock host and the spreadsheet runner are files of the XsigmaBind checkout
# (an editable install). Without them those tests are not added, with a warning.
function(xsigma_add_binding_tests target)
  cmake_parse_arguments(XSB "" "DIRECTORY" "" ${ARGN})
  if(NOT XSB_DIRECTORY)
    set(XSB_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/Testing")
  endif()
  if(CMAKE_VERSION VERSION_LESS 3.22)
    message(WARNING "xsigma_add_binding_tests(${target}) needs CMake 3.22")
    return()
  endif()
  if(NOT Python3_EXECUTABLE)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
  endif()
  get_target_property(_type ${target} TYPE)

  file(GLOB _python_tests "${XSB_DIRECTORY}/Python/test_*.py")
  if(_python_tests AND ${target}_PYTHON_DIR)
    set(_name ${target}.bindings.python)
    add_test(
      NAME ${_name}
      COMMAND "${Python3_EXECUTABLE}" -m pytest -q -p no:cacheprovider
              "${XSB_DIRECTORY}/Python"
      WORKING_DIRECTORY "${XSB_DIRECTORY}/Python"
    )
    get_property(_dirs GLOBAL PROPERTY XSIGMA_BIND_PYTHON_DIRS)
    set(_path)
    foreach(_dir IN LISTS _dirs)
      list(APPEND _path "PYTHONPATH=path_list_prepend:${_dir}")
    endforeach()
    set_tests_properties(
      ${_name} PROPERTIES ENVIRONMENT "XSIGMA_BIND_TESTING=1"
                          ENVIRONMENT_MODIFICATION "${_path}"
                          LABELS "bindings;python"
    )
  endif()

  file(GLOB _java_sources "${XSB_DIRECTORY}/Java/*.java")
  if(_java_sources AND ${target}_JAR)
    find_package(Java 21 REQUIRED COMPONENTS Runtime Development)
    set(_javac_args)
    set(_java_args --enable-native-access=ALL-UNNAMED)
    if(Java_VERSION_MAJOR EQUAL 21) # java.lang.foreign is a preview in 21
      set(_javac_args --release 21 --enable-preview)
      list(APPEND _java_args --enable-preview)
    endif()
    get_property(_jars GLOBAL PROPERTY XSIGMA_BIND_${target}_CLASSPATH)
    set(_classes "${CMAKE_CURRENT_BINARY_DIR}/xsigma_bind_tests/java")
    if(CMAKE_HOST_WIN32)
      set(_cp "${_jars}")
    else()
      string(REPLACE ";" ":" _cp "${_jars}")
    endif()
    # Argument files: a Windows class path holds ";". The jars' paths may hold
    # $<CONFIG>.
    set(_javac_file "${_classes}-javac-$<CONFIG>.txt")
    set(_java_file "${_classes}-java-$<CONFIG>.txt")
    file(GENERATE OUTPUT "${_javac_file}" CONTENT "-cp\n\"${_cp}\"\n")
    if(CMAKE_HOST_WIN32)
      file(GENERATE OUTPUT "${_java_file}" CONTENT "-cp\n\"${_cp};${_classes}\"\n")
    else()
      file(GENERATE OUTPUT "${_java_file}" CONTENT "-cp\n\"${_cp}:${_classes}\"\n")
    endif()
    add_custom_command(
      OUTPUT "${_classes}/stamp.txt"
      COMMAND "${CMAKE_COMMAND}" -E rm -rf "${_classes}"
      COMMAND "${Java_JAVAC_EXECUTABLE}" ${_javac_args} -encoding UTF-8
              "@${_javac_file}" -d "${_classes}" ${_java_sources}
      COMMAND "${CMAKE_COMMAND}" -E touch "${_classes}/stamp.txt"
      DEPENDS ${_java_sources} ${_jars} ${target}_java "${_javac_file}"
      COMMENT "XBind: compiling the Java tests of ${target}"
      VERBATIM
    )
    add_custom_target(${target}_java_tests ALL DEPENDS "${_classes}/stamp.txt")
    foreach(_source IN LISTS _java_sources)
      get_filename_component(_class "${_source}" NAME_WE)
      if(_class MATCHES "Check$")
        add_test(
          NAME ${target}.bindings.java.${_class}
          COMMAND "${Java_JAVA_EXECUTABLE}" ${_java_args} "@${_java_file}"
                  ${_class}
        )
        set_tests_properties(
          ${target}.bindings.java.${_class} PROPERTIES LABELS "bindings;java"
        )
      endif()
    endforeach()
  endif()

  file(GLOB _csharp_sources "${XSB_DIRECTORY}/CSharp/*.cs")
  if(_csharp_sources AND ${target}_ASSEMBLY)
    _xsigma_bind_find_csharp()
    get_property(_assemblies GLOBAL PROPERTY XSIGMA_BIND_${target}_ASSEMBLIES)
    get_property(_dirs GLOBAL PROPERTY XSIGMA_BIND_${target}_CSHARP_DIRS)
    set(_cs_refs)
    foreach(_dll IN LISTS _assemblies)
      string(APPEND _cs_refs "-r:\"${_dll}\"\n")
    endforeach()
    set(_cs_tests "${CMAKE_CURRENT_BINARY_DIR}/xsigma_bind_tests/csharp")
    set(_cs_refs_file "${_cs_tests}-references-$<CONFIG>.rsp")
    file(GENERATE OUTPUT "${_cs_refs_file}" CONTENT "${_cs_refs}")
    # The assemblies and native libraries of the modules go beside each check, so that the
    # runtime finds them without a deps file.
    # One step copies them, so that the checks, which build in parallel, do not copy the same
    # files at the same time.
    set(_cs_copy)
    foreach(_dir IN LISTS _dirs)
      list(APPEND _cs_copy COMMAND "${CMAKE_COMMAND}" -E copy_directory
           "${_dir}" "${_cs_tests}/$<CONFIG>"
      )
    endforeach()
    add_custom_command(
      OUTPUT "${_cs_tests}/copied.stamp"
      COMMAND "${CMAKE_COMMAND}" -E make_directory "${_cs_tests}/$<CONFIG>"
      ${_cs_copy}
      COMMAND "${CMAKE_COMMAND}" -E touch "${_cs_tests}/copied.stamp"
      DEPENDS ${_assemblies} ${target}_csharp
      COMMENT "XBind: gathering the C# assemblies of ${target} for its tests"
      VERBATIM
    )
    set(_cs_outputs)
    foreach(_source IN LISTS _csharp_sources)
      get_filename_component(_class "${_source}" NAME_WE)
      set(_dll "${_cs_tests}/$<CONFIG>/${_class}.dll")
      set(_config "${_cs_tests}/$<CONFIG>/${_class}.runtimeconfig.json")
      file(
        GENERATE
        OUTPUT "${_config}"
        CONTENT
          "{\"runtimeOptions\":{\"tfm\":\"${XSIGMA_BIND_CSHARP_TFM}\",\"rollForward\":\"LatestMajor\",\"framework\":{\"name\":\"Microsoft.NETCore.App\",\"version\":\"8.0.0\"}}}\n"
      )
      add_custom_command(
        OUTPUT "${_cs_tests}/${_class}.stamp"
        COMMAND
          ${XSIGMA_BIND_CSC} -nologo -noconfig -nostdlib -unsafe -nullable:enable
          -langversion:latest "@${XSIGMA_BIND_CSHARP_REFS}" "@${_cs_refs_file}"
          -target:exe "-out:${_dll}" "${_source}"
        COMMAND "${CMAKE_COMMAND}" -E touch "${_cs_tests}/${_class}.stamp"
        DEPENDS "${_source}" "${_cs_tests}/copied.stamp" "${_cs_refs_file}"
        COMMENT "XBind: compiling the C# test ${_class} of ${target}"
        VERBATIM
      )
      list(APPEND _cs_outputs "${_cs_tests}/${_class}.stamp")
      if(_class MATCHES "Check$")
        add_test(NAME ${target}.bindings.csharp.${_class}
                 COMMAND "${XSIGMA_BIND_DOTNET}" "${_dll}"
        )
        set_tests_properties(
          ${target}.bindings.csharp.${_class} PROPERTIES LABELS "bindings;csharp"
        )
      endif()
    endforeach()
    add_custom_target(${target}_csharp_tests ALL DEPENDS ${_cs_outputs})
  endif()

  if(NOT ${target}_XLL)
    return()
  endif()
  file(GLOB _excel_checks "${XSB_DIRECTORY}/Excel/check_*.py")
  set(_mock "${_XSIGMA_BIND_PACKAGE_DIR}/testing")
  if(_excel_checks AND NOT EXISTS "${_mock}/mock_excel.py")
    message(
      WARNING
        "xsigma_add_binding_tests(${target}): ${_mock}/mock_excel.py not found, "
        "so the Excel add-in is not tested. Reinstall XBind."
    )
    set(_excel_checks)
  endif()
  # On Windows, the libraries a shared build of the add-in loads, gathered in one
  # folder: they are built in several (here Logging's is not beside the library's).
  # Elsewhere the add-in finds them through its RPATH.
  set(_dll_dir "$<TARGET_FILE_DIR:${target}_excel>")
  if(WIN32
     AND _excel_checks
     AND _type STREQUAL "SHARED_LIBRARY"
  )
    set(_dll_dir "${CMAKE_CURRENT_BINARY_DIR}/xsigma_bind_tests/excel_dlls")
    add_custom_command(
      TARGET ${target}_excel
      POST_BUILD
      COMMAND "${CMAKE_COMMAND}" -E make_directory "${_dll_dir}"
      COMMAND "${CMAKE_COMMAND}" -E copy_if_different
              "$<TARGET_RUNTIME_DLLS:${target}_excel>" "${_dll_dir}"
      COMMAND_EXPAND_LISTS VERBATIM
    )
  endif()
  foreach(_check IN LISTS _excel_checks)
    get_filename_component(_script "${_check}" NAME_WE)
    set(_name ${target}.bindings.excel.${_script})
    add_test(NAME ${_name} COMMAND "${Python3_EXECUTABLE}" "${_check}"
                                   "${${target}_XLL}" "${_dll_dir}"
    )
    set_tests_properties(
      ${_name} PROPERTIES ENVIRONMENT "XSIGMA_BIND_MOCK_EXCEL_DIR=${_mock}"
                          LABELS "bindings;excel"
    )
  endforeach()

  # Excel loads an add-in that is a single file only: a static build. COM
  # starts the 64-bit Excel when both are installed. Windows only.
  option(XSIGMA_BIND_TEST_EXCEL_APP
         "Test the Excel add-ins in the installed Excel too (starts Excel)" ON
  )
  file(GLOB _spreadsheets "${XSB_DIRECTORY}/Excel/spreadsheets/*.xlsx")
  set(_runner "${_XSIGMA_BIND_PACKAGE_DIR}/testing/run_spreadsheets.ps1")
  set(_excel_app)
  if(WIN32
     AND _spreadsheets
     AND XSIGMA_BIND_TEST_EXCEL_APP
     AND _type STREQUAL "STATIC_LIBRARY"
     AND CMAKE_SIZEOF_VOID_P EQUAL 8
     AND EXISTS "${_runner}"
     AND CMAKE_VERSION VERSION_GREATER_EQUAL 3.24
  )
    cmake_host_system_information(
      RESULT _excel_app QUERY WINDOWS_REGISTRY "HKCR/Excel.Application/CurVer"
      ERROR_VARIABLE _no_excel
    )
  endif()
  find_program(XSIGMA_BIND_POWERSHELL NAMES powershell pwsh)
  if(_excel_app AND XSIGMA_BIND_POWERSHELL)
    set(_name ${target}.bindings.excel_app)
    add_test(
      NAME ${_name}
      COMMAND "${XSIGMA_BIND_POWERSHELL}" -NoProfile -ExecutionPolicy Bypass
              -File "${_runner}" -Xll "${${target}_XLL}" -Folder
              "${XSB_DIRECTORY}/Excel/spreadsheets"
    )
    set_tests_properties(
      ${_name} PROPERTIES LABELS "bindings;excel" RUN_SERIAL ON TIMEOUT 600
    )
  endif()
endfunction()

# Macros preserve the caller's scope for target output variables.
macro(xbind_add_bindings)
  xsigma_add_bindings(${ARGV})
endmacro()
macro(xbind_add_binding_tests)
  xsigma_add_binding_tests(${ARGV})
endmacro()
macro(xbind_add_python_interpreter)
  xsigma_add_python_interpreter(${ARGV})
endmacro()
